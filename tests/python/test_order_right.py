"""Who may order (Spec 33 section 14.11): the core decides, whatever the connector would do.

Every test uses fake values and a recording transport; an opened socket fails the test.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from order_double import LIMIT_BUY, T0, no_sockets, order_double, stored_account, sync

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import AccountHalted
from vector_trading.connectors.service import ConnectorService


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VT_DEMO_ONLY", "VT_CONNECTORS", "VT_CONNECTORS_KEY", "VT_HOME"):
        monkeypatch.delenv(name, raising=False)
    no_sockets(monkeypatch)


def assert_order_right(error: BaseException) -> None:
    assert isinstance(error, AccountHalted)
    assert error.code == "CONNECTOR_HALTED"
    assert error.exit_code == 1
    assert (error.details["reason"], error.details["guard"]) == ("orders_refused", "order_right")


@pytest.mark.parametrize("demo_only", [False, True], ids=["mode-off", "mode-on"])
@pytest.mark.parametrize("connector_id", ["dnse-lightspeed-api-v2", "another-dnse"])
@pytest.mark.parametrize("call", ["submit", "cancel", "enable_live"])
@sync
async def test_a_live_order_sends_nothing_when_the_plugin_would_send_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str, connector_id: str, demo_only: bool
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1" if demo_only else "0")
    cls = order_double(connector_id, host="openapi.dnse.com.vn")
    store = MemoryStore()
    store.save(stored_account(connector_id))
    service = ConnectorService(
        tmp_path,
        store=store,
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={connector_id: cls},
        demo_transport=cls.network,
    )
    target = f"{connector_id}:main"
    refused: BaseException | None = None
    try:
        if call == "submit":
            await service.submit(target, LIMIT_BUY, dry_run=False)
        elif call == "cancel":
            await service.cancel(target, "right-1")
        else:
            service.enable_live(target, max_order_value="1000", caps_currency="USDT")
    except Exception as error:
        refused = error
    finally:
        await service.aclose()

    assert cls.network.requests == []
    assert cls.built == []
    assert refused is not None, "the call was not refused"
    assert_order_right(refused)
    assert connector_id in str(refused)
    assert "Nothing was sent." in str(refused)
