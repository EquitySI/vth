"""``vth live run`` ids on ``bybit-sandbox``, through the connector service over ``BybitMock``.

A new sandbox account's ids are longer than Bybit's ``orderLinkId``. Each test runs on a
temporary home and a mock transport; nothing here opens a socket.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from vector_trading.connectors.base import Connector
from vector_trading.connectors.errors import ConstraintViolation, UnknownOrderState
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
from vector_trading.connectors.venues.bybit.testing import API_KEY, API_SECRET, BybitMock
from vector_trading.services.live import client_order_id

TARGET = "bybit-sandbox:main"
REFERENCE = AccountRef("bybit-sandbox", "main")
BAR = datetime.fromtimestamp(1796774400, tz=UTC)
CORE_ID = "bybit-sandbox-main-1796774400-BTCUSDT-1"
LINK = "_main-1796774400-BTCUSDT-1"


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


def _service(home: Path, mock: BybitMock) -> ConnectorService:
    """A service of its own over ``home``: a new one stands for a new process."""

    class Mocked(BybitSandbox):
        def __init__(self, config: ConnectorConfig, **kwargs: Any) -> None:
            kwargs["http"] = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
            super().__init__(config, **kwargs)

    classes: dict[str, type[Connector]] = {"bybit-sandbox": Mocked}
    return ConnectorService(
        home,
        clock=mock.client_clock,
        connectors=classes,
        order_proof=lambda connector_id, cls: None,
    )


async def _ready(home: Path, mock: BybitMock) -> ConnectorService:
    service = _service(home, mock)
    service.add_account(TARGET, fields={"api_key": API_KEY, "api_secret": API_SECRET})
    await service.auth(TARGET)
    service.enable_live(TARGET, max_order_value="1000", caps_currency="USDT")
    return service


def _order(order_id: str) -> dict[str, str]:
    return {
        "client_order_id": order_id,
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "0.005",
        "limit_price": "1000",
    }


def _creates(mock: BybitMock) -> list[Any]:
    return [item for item in mock.requests if item.path == "/v5/order/create"]


@sync
async def test_a_live_run_id_is_sent_once_and_read_back_in_another_process(
    tmp_path: Path,
) -> None:
    mock = BybitMock()
    service = await _ready(tmp_path, mock)
    order_id = client_order_id(REFERENCE, BAR, "BTCUSDT", 1)
    assert order_id == CORE_ID and len(order_id) == 39

    first = await service.submit(TARGET, _order(order_id), dry_run=False)

    assert first["ack"]["duplicate"] is False
    assert first["ack"]["client_order_id"] == CORE_ID
    (create,) = _creates(mock)
    assert create.payload["orderLinkId"] == LINK and len(LINK) == 26
    assert list(service.send_journal(TARGET).read()) == [CORE_ID]
    assert {row["client_order_id"] for row in service.audit(TARGET).read()} == {CORE_ID}

    requests = len(mock.requests)
    again = await service.submit(TARGET, _order(order_id), dry_run=False)
    assert again["ack"]["duplicate"] is True
    assert len(mock.requests) == requests
    await service.aclose()

    other = _service(tmp_path, mock)
    orders = await other.open_orders(TARGET)
    assert [item["client_order_id"] for item in orders] == [CORE_ID]
    mock.fill_one([LINK])
    page = await other.fills(TARGET)
    assert [item["client_order_id"] for item in page["fills"]] == [CORE_ID]
    fills, unreadable = other.fill_journal(TARGET).read()
    assert [item["client_order_id"] for item in fills] == [CORE_ID] and unreadable == 0
    assert len(_creates(mock)) == 1
    await other.aclose()


@sync
async def test_an_id_refused_before_stays_used_and_the_next_bar_sends(tmp_path: Path) -> None:
    """D9: a refusal inside ``connector.submit`` uses up the id."""
    mock = BybitMock()
    service = await _ready(tmp_path, mock)
    # One send first, so the instrument is cached and a refused repeat needs no venue read.
    earlier = client_order_id(REFERENCE, BAR - timedelta(days=1), "BTCUSDT", 1)
    await service.submit(TARGET, _order(earlier), dry_run=False)
    refused = client_order_id(REFERENCE, BAR, "BTCUSDT", 1)
    request = OrderRequest(
        client_order_id=refused,
        symbol="BTCUSDT",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("0.005"),
        limit_price=Decimal("1000"),
    )
    service.send_journal(TARGET).reserve(
        refused, mock.client_clock(), Decimal("5"), request.to_dict()
    )
    service.audit(TARGET).write(
        at=mock.client_clock(),
        action="submit",
        account=TARGET,
        environment=Environment.SANDBOX,
        dry_run=False,
        client_order_id=refused,
        request=request,
        risk={"ok": True, "order_value": "5", "checks": []},
        sent=True,
        result=None,
        error=ConstraintViolation("Bybit takes an orderLinkId of 1 to 36 characters."),
        latency_ms=1,
    )
    requests = len(mock.requests)

    with pytest.raises(UnknownOrderState) as caught:
        await service.submit(TARGET, _order(refused), dry_run=False)

    assert caught.value.code == "ORDER_UNKNOWN"
    assert len(mock.requests) == requests

    following = client_order_id(REFERENCE, BAR + timedelta(days=1), "BTCUSDT", 1)
    sent = await service.submit(TARGET, _order(following), dry_run=False)
    assert sent["ack"]["duplicate"] is False
    assert [item.payload["orderLinkId"] for item in _creates(mock)][1:] == [
        "_main-1796860800-BTCUSDT-1"
    ]
    await service.aclose()
