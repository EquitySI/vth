"""``vth plugins`` through the gateway (Spec 37 section 5): the three changes are refused before
the service runs, and ``plugins list`` answers ``vt.plugins.list.v1`` without a process."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.services import plugin_manager

CHANGES = {
    "plugins install": ["plugins", "install", "vector-trading-exec", "--path", "nope"],
    "plugins update": ["plugins", "update", "vector-trading-exec"],
    "plugins remove": ["plugins", "remove", "vector-trading-exec"],
}


@pytest.fixture
def no_process(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Fail any process the plugin manager would start, and nothing installed."""
    started: list[list[str]] = []

    def refuse(argv: list[str], **kwargs: Any) -> Any:
        started.append(argv)
        raise AssertionError(f"the gateway started a process: {argv}")

    monkeypatch.setattr(plugin_manager, "_run", refuse)
    monkeypatch.setattr(plugin_manager, "_distribution", lambda name: None)
    return started


@pytest.mark.parametrize("name", sorted(CHANGES))
def test_a_change_is_not_available_through_the_gateway(
    client: TestClient, no_process: list[list[str]], name: str
) -> None:
    response = client.post("/api/v1/cli", json={"argv": CHANGES[name]})
    assert response.status_code == 200
    envelope = response.json()
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "USAGE"
    assert envelope["error"]["message"] == f"'{name}' is not available through the gateway."
    assert no_process == []


@pytest.mark.parametrize("name", sorted(CHANGES))
def test_a_change_on_the_stream_ends_with_the_error(
    client: TestClient, no_process: list[list[str]], name: str
) -> None:
    response = client.post("/api/v1/cli/stream", json={"argv": [*CHANGES[name], "--ndjson"]})
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert events, response.text
    last = events[-1]
    assert last["event"] == "error"
    assert last["error"]["message"] == f"'{name}' is not available through the gateway."
    assert no_process == []


def test_plugins_list_answers_through_the_gateway(
    client: TestClient, no_process: list[list[str]]
) -> None:
    envelope = client.post("/api/v1/cli", json={"argv": ["plugins", "list"]}).json()
    assert envelope["ok"] is True, envelope
    assert envelope["schema"] == "vt.plugins.list.v1"
    data = envelope["data"]
    assert set(data) == {"install_mode", "changes", "cli", "items", "starter"}
    assert {row["group"] for row in data["starter"]} == {
        "crypto", "vietnam", "global", "execution",
    }  # fmt: skip
    assert [item["name"] for item in data["items"]] == [
        "vector-trading-connectors",
        "vector-trading-exec",
    ]
    assert {item["status"] for item in data["items"]} == {"not_installed"}
    assert no_process == []
