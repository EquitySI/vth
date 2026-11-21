"""The gateway runs commands in process and streams their events (Spec 28 section 3)."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(tmp_path)})
    with TestClient(create_app(settings, web_dist=tmp_path / "none")) as c:
        yield c


def test_run_returns_the_json_envelope(client: TestClient) -> None:
    out = client.post("/api/v1/cli", json={"argv": ["version"]}).json()
    assert out["ok"] is True and out["schema"] == "vt.version.v1"


def test_a_failed_command_is_http_200_with_an_error_envelope(client: TestClient) -> None:
    response = client.post("/api/v1/cli", json={"argv": ["runs", "show", "r_nope"]})
    assert response.status_code == 200
    out = response.json()
    assert out["ok"] is False
    assert out["error"]["code"] == "ALPHA_NOT_FOUND"


def test_commands_not_for_the_gateway_are_refused(client: TestClient) -> None:
    out = client.post("/api/v1/cli", json={"argv": ["serve"]}).json()
    assert out["ok"] is False and out["error"]["code"] == "USAGE"
    out = client.post("/api/v1/cli", json={"argv": ["nonsense"]}).json()
    assert out["error"]["code"] == "USAGE"


def test_stream_ends_with_a_result_event(client: TestClient) -> None:
    response = client.post("/api/v1/cli/stream", json={"argv": ["data", "sample", "--bars", "60"]})
    events = [json.loads(line) for line in response.text.splitlines() if line]
    assert events[0]["event"] == "start" and events[0]["call_id"].startswith("c_")
    assert events[-1]["event"] == "result"
    assert events[-1]["data"]["id"] == "sample_panel"


def test_the_command_list_matches_the_registry(client: TestClient) -> None:
    rows = client.get("/api/v1/cli/commands").json()
    names = {r["name"] for r in rows}
    assert {"backtest", "runs list", "alphas list", "data download", "ohlcv catalog"} <= names
    assert "serve" not in names
