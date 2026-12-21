"""The fake connector keeps its order book and session across service instances (Spec 33 D9).

The store is ``$VT_HOME/connectors/<stem>.fake.json`` (``account_files.account_stem``): the
credential document
stays encrypted, while this plain document holds only orders, fills, the sequence and the
authenticated flag. Two ``ConnectorService`` instances over one home prove a second process reads
it back.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors.account_files import account_file
from vector_trading.connectors.errors import AuthRequired, DuplicateOrder
from vector_trading.connectors.fake import OTP_CODE, FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService

STORE_MARKER = "secret-store-marker-c0de"
CREDS = {"api_key": "public-key-1234", "api_secret": STORE_MARKER}
CAP = "1000"
ORDER = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}
MARK = "31000"


def _venue(svc: ConnectorService, target: str = "fake:main") -> Any:
    """The connector the service opened; callers of the service never receive it."""
    return svc._open[target]


def _store_file(home: Path, connector: str = "fake", account: str = "main") -> Path:
    return account_file(home / "connectors", connector, account, ".fake.json")


def test_the_store_is_named_from_the_account_stem(tmp_path: Path) -> None:
    """``fake-otp:main`` and ``fake:otp-main`` keep two books; ``fake:main`` keeps its name."""

    def book(cls: type[FakeConnector] | type[FakeOtpConnector], account: str) -> Path | None:
        config = ConnectorConfig(cls.id, account, Environment.SANDBOX)
        return cls(config, root=tmp_path).store_path

    assert book(FakeConnector, "main") == tmp_path / "fake-main.fake.json"
    assert book(FakeOtpConnector, "main") == tmp_path / "fake%2Dotp-main.fake.json"
    assert book(FakeConnector, "otp-main") == tmp_path / "fake-otp%2Dmain.fake.json"


def test_two_accounts_that_once_shared_a_book_name_keep_their_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOME", str(tmp_path))

    async def scenario(home: Path) -> None:
        async with ConnectorService(home) as svc:
            svc.add_account("fake-otp:main", environment="sandbox", fields=CREDS)
            await svc.auth("fake-otp:main")
            await svc.auth("fake-otp:main", {"otp": OTP_CODE})
            svc.add_account(
                "fake:otp-main",
                environment="sandbox",
                fields=CREDS,
                max_order_value=CAP,
                caps_currency="USDT",
            )
            await svc.auth("fake:otp-main")
            await svc.submit("fake:otp-main", ORDER, dry_run=False, reference_price=MARK)
        otp = json.loads(_store_file(home, "fake-otp").read_text(encoding="utf-8"))
        plain = json.loads(_store_file(home, "fake", "otp-main").read_text(encoding="utf-8"))
        assert (otp["authenticated"], list(otp["orders"])) == (True, [])
        assert (plain["authenticated"], list(plain["orders"])) == (True, ["c1"])
        assert not (home / "connectors" / "fake-otp-main.fake.json").exists()

    asyncio.run(scenario(tmp_path))


def test_two_services_read_one_order_book(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Same id and content is one venue write and a duplicate ack; other content is refused."""
    monkeypatch.setenv("VT_HOME", str(tmp_path))

    async def scenario(home: Path) -> None:
        async with ConnectorService(home) as first, ConnectorService(home) as second:
            first.add_account(
                "fake:main",
                environment="sandbox",
                fields=CREDS,
                max_order_value=CAP,
                caps_currency="USDT",
            )
            await first.auth("fake:main")

            first_result = await first.submit(
                "fake:main", ORDER, dry_run=False, reference_price=MARK
            )
            ack = first_result["ack"]
            assert ack["duplicate"] is False
            assert ack["status"] == "FILLED"
            assert _venue(first).transport.writes == 1

            second_result = await second.submit(
                "fake:main", ORDER, dry_run=False, reference_price=MARK
            )
            assert second_result["ack"]["duplicate"] is True
            assert second_result["ack"]["client_order_id"] == "c1"
            assert second_result["ack"]["venue_order_id"] == ack["venue_order_id"]
            assert second_result["ack"]["submitted_at"] == ack["submitted_at"]
            assert _venue(second).transport.writes == 0
            assert _venue(first).transport.writes + _venue(second).transport.writes == 1

            with pytest.raises(DuplicateOrder) as caught:
                await second.submit(
                    "fake:main", dict(ORDER, qty="0.02"), dry_run=False, reference_price=MARK
                )
            assert caught.value.code == "ORDER_DUPLICATE"
            assert caught.value.details["client_order_id"] == "c1"
            assert _venue(second).transport.writes == 0

            stored = json.loads(_store_file(home).read_text(encoding="utf-8"))
            assert stored["authenticated"] is True
            assert list(stored["orders"]) == ["c1"]
            assert stored["sequence"] == 1
            assert len(stored["fills"]) == 1

    asyncio.run(scenario(tmp_path))


def test_fake_otp_session_survives_a_second_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stored encrypted session alone is not enough for fake-otp; its flag is persisted."""
    monkeypatch.setenv("VT_HOME", str(tmp_path))

    async def scenario(home: Path) -> None:
        async with ConnectorService(home) as first, ConnectorService(home) as second:
            first.add_account("fake-otp:main", environment="sandbox", fields=CREDS)
            step = await first.auth("fake-otp:main")
            assert step["step"] is not None
            assert step["step"]["id"] == "otp"

            done = await first.auth("fake-otp:main", {"otp": OTP_CODE})
            assert done["authenticated"] is True

            snapshot = await second.account_snapshot("fake-otp:main")
            assert snapshot["account_id"] == "fake-otp:main"
            assert second.get_account("fake-otp:main")["key"] == "fake-otp:main"

        stored = json.loads(_store_file(home, "fake-otp").read_text(encoding="utf-8"))
        assert stored["authenticated"] is True

    asyncio.run(scenario(tmp_path))


def test_fake_otp_needs_its_store_for_a_second_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the persisted flag the OTP plan cannot be refreshed: the hypothesis, proved."""
    monkeypatch.setenv("VT_HOME", str(tmp_path))

    async def scenario(home: Path) -> None:
        async with ConnectorService(home) as first:
            first.add_account("fake-otp:main", environment="sandbox", fields=CREDS)
            await first.auth("fake-otp:main")
            await first.auth("fake-otp:main", {"otp": OTP_CODE})
        _store_file(home, "fake-otp").unlink()

        async with ConnectorService(home) as second:
            with pytest.raises(AuthRequired) as caught:
                await second.account_snapshot("fake-otp:main")
            assert caught.value.code == "CONNECTOR_AUTH_REQUIRED"

    asyncio.run(scenario(tmp_path))


def test_without_a_root_the_fake_stays_in_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No ``VT_HOME`` means no store: the contract suite's in-memory path is unchanged."""
    monkeypatch.delenv("VT_HOME", raising=False)

    async def scenario(home: Path) -> None:
        async with ConnectorService(home) as svc:
            svc.add_account(
                "fake:main",
                environment="sandbox",
                fields=CREDS,
                max_order_value=CAP,
                caps_currency="USDT",
            )
            await svc.auth("fake:main")
            await svc.submit("fake:main", ORDER, dry_run=False, reference_price=MARK)
        assert not _store_file(home).exists()

    asyncio.run(scenario(tmp_path))


def test_store_file_holds_no_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The plain order book never carries the credential values, and it is 0600."""
    monkeypatch.setenv("VT_HOME", str(tmp_path))

    async def scenario(home: Path) -> None:
        async with ConnectorService(home) as svc:
            svc.add_account(
                "fake:main",
                environment="sandbox",
                fields=CREDS,
                max_order_value=CAP,
                caps_currency="USDT",
            )
            await svc.auth("fake:main")
            await svc.submit("fake:main", ORDER, dry_run=False, reference_price=MARK)
        store = _store_file(home)
        text = store.read_text(encoding="utf-8")
        assert STORE_MARKER not in text
        assert CREDS["api_key"] not in text
        if os.name == "posix":
            assert stat.S_IMODE(store.stat().st_mode) == 0o600

    asyncio.run(scenario(tmp_path))
