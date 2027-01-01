"""``vth alphas evals`` and ``vth alphas auto-eval`` through the CLI and the gateway (Spec 29
section 9): only a person turns the switch on."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from tests.python.fake_harness_plugin import made_harnesses, python_path
from vector_trading.cli import runner
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.alpha_eval import store as evals
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat import ChatStore, get_db_path
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed(home: Path) -> tuple[str, str]:
    chat = ChatStore(get_db_path(home))
    first = chat.create_session(harness="claude", model="m").id
    second = chat.create_session(harness="claude", model="m").id
    store = evals.EvalStore(get_db_path(home))
    for sid, alphas in ((first, ["a", "b"]), (second, ["c"])):
        store.add_turn(
            [evals.NewRecord("x.py", a, "changed", "h0", "h1", "queued", None) for a in alphas],
            session_id=sid,
            message_id="m",
            bot_id=None,
            schedule_id=None,
            origin="local",
        )
    return first, second


def test_evals_shape_session_and_limit(home: Path, pbt: Callable[..., Out]) -> None:
    first, _second = _seed(home)
    out = pbt("alphas", "evals", "--json")
    assert out.code == 0, out.stderr
    data = out.json()["data"]
    assert data["enabled"] is False
    assert len(data["evals"]) == 3
    row = data["evals"][0]
    assert {"id", "turn_id", "session_id", "alpha", "state", "benchmark", "check"} <= set(row)
    assert "request_json" not in row
    only = pbt("alphas", "evals", "--session", first, "--json").json()["data"]["evals"]
    assert sorted(r["alpha"] for r in only) == ["a", "b"]
    assert len(pbt("alphas", "evals", "--limit", "1", "--json").json()["data"]["evals"]) == 1
    assert len(pbt("alphas", "evals", "--limit", "200", "--json").json()["data"]["evals"]) == 3
    for bad in ("0", "201"):
        refused = pbt("alphas", "evals", "--limit", bad, "--json")
        assert refused.code != 0
        assert "--limit must be from 1 to 200" in refused.json()["error"]["message"]


def test_evals_text_is_one_table(home: Path, pbt: Callable[..., Out]) -> None:
    _seed(home)
    out = pbt("alphas", "evals")
    assert out.code == 0
    assert out.stdout.splitlines()[0] == "auto-eval  off"
    assert "Alpha" in out.stdout and "queued" in out.stdout


def _as_person(monkeypatch: pytest.MonkeyPatch, *words: str) -> None:
    """The person typed ``vth alphas auto-eval <words>`` on their own terminal."""
    monkeypatch.setattr(sys, "argv", ["vth", "alphas", "auto-eval", *words])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.delenv("VT_BOT_ID", raising=False)


def test_the_switch_is_off_by_default(home: Path, pbt: Callable[..., Out]) -> None:
    out = pbt("alphas", "auto-eval", "--json")
    assert out.code == 0
    assert out.json()["data"] == {"enabled": False}
    assert not (home / "evals").exists()


def test_a_person_turns_it_on_and_off(
    home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    _as_person(monkeypatch, "on")
    assert pbt("alphas", "auto-eval", "on", "--json").json()["data"] == {"enabled": True}
    assert evals.enabled(home) is True
    assert pbt("alphas", "auto-eval", "--json").json()["data"] == {"enabled": True}
    _as_person(monkeypatch, "off")
    assert pbt("alphas", "auto-eval", "off", "--json").json()["data"] == {"enabled": False}
    assert evals.enabled(home) is False


def test_a_program_that_starts_vth_cannot_turn_it_on(
    home: Path, pbt: Callable[..., Out], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "_leads_terminal", lambda: False)  # a chat turn's harness
    monkeypatch.setattr(sys, "argv", ["vth", "alphas", "auto-eval", "on"])
    out = pbt("alphas", "auto-eval", "on", "--json")
    assert out.code != 0
    assert "only a person turns evaluation on" in out.json()["error"]["message"]
    assert evals.enabled(home) is False
    assert pbt("alphas", "auto-eval", "off", "--json").json()["data"] == {"enabled": False}
    assert pbt("alphas", "auto-eval", "maybe", "--json").code != 0


def test_a_child_process_without_a_terminal_cannot_turn_it_on(tmp_path: Path) -> None:
    out = _vth(tmp_path, None, "alphas", "auto-eval", "on", "--json")
    assert out.returncode != 0
    assert "only a person turns evaluation on" in json.loads(out.stdout)["error"]["message"]
    assert evals.enabled(tmp_path) is False


@pytest.fixture
def local_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    with TestClient(create_app(settings, web_dist=tmp_path / "none")) as c:
        yield c


def test_the_web_switch_through_the_local_gateway(local_client: TestClient, tmp_path: Path) -> None:
    on = local_client.post("/api/v1/cli", json={"argv": ["alphas", "auto-eval", "on"]}).json()
    assert on["ok"] is True and on["data"] == {"enabled": True}
    assert evals.enabled(tmp_path) is True
    shown = local_client.post("/api/v1/cli", json={"argv": ["alphas", "evals"]}).json()
    assert shown["ok"] is True and shown["data"] == {"enabled": True, "evals": []}
    off = local_client.post("/api/v1/cli", json={"argv": ["alphas", "auto-eval", "off"]}).json()
    assert off["data"] == {"enabled": False}


def test_the_phone_is_refused_both(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(app) as client:
        state: RemoteState = app.state.remote
        code = state.store.create_code(ttl_seconds=300).code
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code, "device_name": "Phone", "platform": "ios"},
        ).json()
        auth = {"Authorization": f"Bearer {paired['token']}"}
        for argv in (["alphas", "auto-eval", "on"], ["alphas", "auto-eval"], ["alphas", "evals"]):
            resp = client.post("/api/v1/cli", json={"argv": argv}, headers=auth)
            assert resp.status_code == 403, argv
            assert resp.json()["error"]["kind"] == "FORBIDDEN_COMMAND", resp.text
    assert evals.enabled(tmp_path) is False


def _bots_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    store = BotStore(home, lambda: datetime(2026, 11, 30, tzinfo=UTC))
    store.ensure_father()
    store.create("analyst", name="Analyst", platform_access="read")
    return home


def _vth(home: Path, bot: str | None, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VT_BOT_", "VT_"))}
    env["PYTHONPATH"] = python_path(REPO_ROOT)
    env["VT_HOME"] = str(home)
    if bot is not None:
        env["VT_BOT_ID"] = bot
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        start_new_session=True,
    )


def _error(out: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    error: dict[str, Any] = json.loads(out.stdout)["error"]
    return error


def test_the_father_may_read_evals_and_is_refused_the_switch(tmp_path: Path) -> None:
    home = _bots_home(tmp_path)
    shown = _vth(home, "father", "alphas", "evals", "--json")
    assert shown.returncode == 0, shown.stderr
    assert json.loads(shown.stdout)["data"]["enabled"] is False
    for args in (("alphas", "auto-eval", "on"), ("alphas", "auto-eval")):
        refused = _vth(home, "father", *args, "--json")
        assert refused.returncode != 0
        assert _error(refused)["code"] == "BOT_FORBIDDEN", refused.stdout
    assert evals.enabled(home) is False


def test_a_member_bot_is_refused_both(tmp_path: Path) -> None:
    home = _bots_home(tmp_path)
    for args in (("alphas", "evals"), ("alphas", "auto-eval", "on"), ("alphas", "auto-eval")):
        refused = _vth(home, "analyst", *args, "--json")
        assert refused.returncode != 0
        assert _error(refused)["code"] == "BOT_FORBIDDEN", refused.stdout
    assert evals.enabled(home) is False
