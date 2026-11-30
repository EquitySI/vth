"""``vth alphas eval-run`` and ``vth alphas eval-step``: started by vth itself, never by the
gateway, the Father or the phone (Spec 29 sections 9.5 and 9.6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots.store import BotStore
from vector_trading.services.remote import scopes as remote_scopes
from vector_trading.services.settings import load_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMANDS = (["alphas", "eval-run", "0" * 32], ["alphas", "eval-step"])


def test_an_unknown_turn_has_no_records(home: Path, pbt: Callable[..., Out]) -> None:
    out = pbt("alphas", "eval-run", "0" * 32, "--json")
    assert out.code == 0, out.stderr
    assert out.json()["data"] == {"turn_id": "0" * 32, "records": 0}
    assert not (home / "evals").exists()


def test_eval_step_without_its_file_does_not_run(home: Path, pbt: Callable[..., Out]) -> None:
    out = pbt("alphas", "eval-step", "--json")
    assert out.code == 0, out.stderr
    assert out.json()["data"] == {"ran": False}
    assert not (home / "eval-step.result.json").exists()


def test_the_local_gateway_runs_neither(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    with TestClient(create_app(settings, web_dist=tmp_path / "none")) as client:
        names = {row["name"] for row in client.get("/api/v1/cli/commands").json()}
        assert "alphas eval-run" not in names and "alphas eval-step" not in names
        for argv in COMMANDS:
            out = client.post("/api/v1/cli", json={"argv": argv}).json()
            assert out["ok"] is False and out["error"]["code"] == "USAGE", out


def test_the_phone_is_refused_both(tmp_path: Path) -> None:
    assert {"alphas eval-run", "alphas eval-step"} <= remote_scopes.REFUSED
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
        for argv in COMMANDS:
            resp = client.post("/api/v1/cli", json={"argv": argv}, headers=auth)
            assert resp.status_code == 403, argv
            assert resp.json()["error"]["kind"] == "FORBIDDEN_COMMAND", resp.text


def test_the_father_is_refused_both(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    BotStore(home, lambda: datetime(2026, 11, 30, tzinfo=UTC)).ensure_father()
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update({"PYTHONPATH": str(REPO_ROOT), "VT_HOME": str(home), "VT_BOT_ID": "father"})
    for argv in COMMANDS:
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "vector_trading.cli.main", *argv, "--json"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode != 0, argv
        assert json.loads(done.stdout)["error"]["code"] == "BOT_FORBIDDEN", done.stdout
