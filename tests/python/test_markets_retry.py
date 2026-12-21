"""``data markets list`` asks a source again at most once, so a screen with no network says so in
about a second instead of after 7.5 s (the new-alpha screen waits for it).

Nothing opens a socket: the transport refuses every request and the pauses are recorded.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli.main import app
from vector_trading.services import sources
from vector_trading.services.sources import Http
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource


@pytest.fixture(autouse=True)
def no_vendor_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(BinanceSource, "_info", {})
    monkeypatch.setattr(DnseSource, "_cache", {})
    monkeypatch.setattr(BinanceSource, "min_delay", 0.0)  # the pauses below are retries alone


class Offline:
    """A transport on a machine with no network: every request fails to connect."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.pauses: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        raise httpx.ConnectError("refused", request=request)

    def client(self, **kwargs: Any) -> Http:
        kwargs.pop("transport", None)
        return Http(httpx.MockTransport(self), sleep=self.pauses.append, **kwargs)


def test_markets_list_with_no_network_asks_twice_and_pauses_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "alphas").mkdir()
    offline = Offline()
    monkeypatch.setattr(sources, "Http", lambda **kwargs: offline.client(**kwargs))

    result = CliRunner().invoke(app, ["data", "markets", "list", "--json", "--home", str(tmp_path)])

    envelope = json.loads(result.stdout)
    assert envelope["ok"] is False
    assert "cannot reach" in envelope["error"]["message"]
    assert len(offline.requests) == 2  # the first ask and one retry
    assert offline.pauses == [0.5]  # 0.5 s, not 0.5 + 1 + 2 + 4 s
