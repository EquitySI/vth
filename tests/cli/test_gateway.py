"""The gateway runs commands in process and streams their events (Spec 28 section 3)."""

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.test_chat import _make_fake_agy
from tests.cli.test_harness_program_caller import seed_harness, stand_in_harnesses
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")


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
    assert out["error"]["code"] == "STORE_ERROR"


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


def test_chat_harnesses_through_gateway(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression test: 'chat harnesses' and 'chat harnesses list' work through gateway."""
    stand_in_harnesses(monkeypatch, agy="1.6.2")
    started: list[str] = []
    popen = subprocess.Popen

    def recorded(argv: Any, *args: Any, **options: Any) -> Any:
        started.append(argv if isinstance(argv, str) else os.fspath(argv[0]))
        return popen(argv, *args, **options)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "Popen", recorded)
    res = client.post("/api/v1/cli", json={"argv": ["chat", "harnesses"]})
    assert res.status_code == 200
    out = res.json()
    assert out["ok"] is True
    assert out["schema"] == "vt.chat.harnesses.v1"
    assert "items" in out["data"]
    [agy] = [h for h in out["data"]["items"] if h["name"] == "agy"]
    assert (agy["status"], agy["path"], agy["version"]) == ("ready", "/stand-in/agy", "1.6.2")

    res_list = client.post("/api/v1/cli", json={"argv": ["chat", "harnesses", "list"]})
    assert res_list.status_code == 200
    out_list = res_list.json()
    assert out_list["ok"] is True
    assert out_list["schema"] == "vt.chat.harnesses.v1"
    assert out_list["data"] == out["data"]
    # The server warms up its completions in the background, with a helper in this Python.
    others = [program for program in started if not Path(program).name.startswith("python")]
    assert others == [], "a harness of this computer was started"


def test_chat_send_stream_deltas_through_gateway(client: TestClient) -> None:
    """Regression test: chat send --ndjson streams delta events through the gateway."""
    home: Path = client.app.state.ctx.settings.home
    fake_bin = _make_fake_agy(home)

    seed_harness(home, "agy", fake_bin)

    stream_res = client.post(
        "/api/v1/cli/stream",
        json={"argv": ["chat", "send", "--ndjson", "--new", "stream prompt"]},
    )
    assert stream_res.status_code == 200
    events = [json.loads(line) for line in stream_res.text.splitlines() if line]
    event_names = [e["event"] for e in events]
    assert "start" in event_names
    assert "delta" in event_names
    assert "result" in event_names

    deltas = [e["text"] for e in events if e.get("event") == "delta"]
    assert "".join(deltas) == "hello world"

    res_ev = next(e for e in events if e.get("event") == "result")
    assert res_ev["ok"] is True
    assert res_ev["schema"] == "vt.chat.send.v1"
    assert res_ev["data"]["message"]["content"] == "hello world"
