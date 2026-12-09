"""``vth connectors log`` (Spec 33 section 14.6, CCR-33-7): one log of orders and account events.

A temporary home, the ``fake`` sandbox connector and the gateway's own test client: nothing
reaches a network, a stored account or a venue.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.cli.conftest import Out
from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as cli
from vector_trading.cli.main import root_command
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.settings import load_settings

Pbt = Callable[..., Out]
SCHEMA = "vt.connectors.log.v1"
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": "S3CR3T-MARKER-7f1d"})
ORDER = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}
ITEM_KEYS = {
    "at",
    "kind",
    "actor",
    "client_order_id",
    "symbol",
    "side",
    "order_value",
    "currency",
    "price_source",
    "error",
    "reason",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name in ("VT_CANCEL_FILE", "VT_BOT_ID"):
            monkeypatch.delenv(name)


def data(out: Out) -> dict[str, Any]:
    document = out.json()
    assert out.code == 0, out.stdout + out.stderr
    assert document["ok"] is True, document
    return document["data"]  # type: ignore[no-any-return]


def ready(pbt: Pbt) -> None:
    data(
        pbt(
            "connectors",
            "add",
            "fake",
            "--account",
            "main",
            "--env",
            "sandbox",
            "--fields-file",
            "-",
            "--json",
            input=CREDENTIALS,
        )
    )
    data(pbt("connectors", "auth", "fake:main", "--json"))
    data(
        pbt(
            "connectors",
            "enable",
            "fake:main",
            "--max-order-value",
            "100000",
            "--caps-currency",
            "USDT",
            "--json",
        )
    )


def submit(pbt: Pbt, order_id: str, *extra: str) -> Out:
    return pbt(
        "connectors", "submit", "fake:main", "--order", "-", *extra, "--json",
        input=json.dumps({**ORDER, "client_order_id": order_id}),
    )  # fmt: skip


def log(pbt: Pbt, *extra: str) -> dict[str, Any]:
    out = pbt("connectors", "log", "fake:main", *extra, "--json")
    assert out.json()["schema"] == SCHEMA
    return data(out)


def pair(client: TestClient, app: Any, name: str) -> tuple[str, dict[str, str]]:
    state: RemoteState = app.state.remote
    code = state.store.create_code(ttl_seconds=300)
    response = client.post(
        "/api/v1/remote/pair",
        json={"code": code.code, "device_name": name, "platform": "ios"},
    )
    assert response.status_code == 200
    body = response.json()
    return body["device_id"], {"Authorization": f"Bearer {body['token']}"}


def test_the_command_is_registered_for_the_gateway_and_refused_to_the_phone() -> None:
    root_command()
    spec = runner.REGISTRY["connectors log"]
    assert (spec.schema, spec.gateway, spec.stream) == (SCHEMA, True, False)
    assert "connectors log" in scopes.REFUSED
    assert "connectors log" not in scopes.MOBILE
    with pytest.raises(CommandForbidden) as caught:
        scopes.check(["connectors", "log", "--", "fake:main"])
    assert caught.value.reason == "command"


def test_the_log_lists_orders_and_events_with_their_actors(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready(pbt)  # sign_in and enable, by the person at the terminal
    assert data(submit(pbt, "t1", "--live"))["dry_run"] is False  # a real send on the sandbox
    data(pbt("connectors", "halt", "fake:main", "--reason", "drift alert", "--json"))
    refused = submit(pbt, "t2", "--live")
    assert refused.json()["ok"] is False
    data(pbt("connectors", "resume", "fake:main", "--json"))
    monkeypatch.setenv("VT_BOT_ID", "analyst")
    data(submit(pbt, "b1"))  # a bot's dry run
    monkeypatch.delenv("VT_BOT_ID")

    body = log(pbt)
    assert set(body) == {"key", "items", "total"}
    assert body["key"] == "fake:main"
    assert body["total"] == len(body["items"]) == 7
    for item in body["items"]:
        assert set(item) == ITEM_KEYS
    stamps = [item["at"] for item in body["items"]]
    assert stamps == sorted(stamps, reverse=True)
    by_kind = {(item["kind"], item["client_order_id"]): item for item in body["items"]}
    assert by_kind[("dry_run", "b1")]["actor"] == "bot:analyst"
    assert by_kind[("sent", "t1")]["actor"] == "user"
    assert by_kind[("halt", None)]["reason"] == "drift alert"
    assert by_kind[("refused", "t2")]["error"] == "CONNECTOR_HALTED"
    assert {item["actor"] for item in body["items"]} == {"user", "bot:analyst"}
    # two local files, nothing else: the log wrote no file of its own
    names = sorted(p.name for p in (home / "connectors").iterdir())
    assert "fake-main.events.jsonl" in names and "fake-main.orders.jsonl" in names
    assert stat.S_IMODE((home / "connectors" / "fake-main.events.jsonl").stat().st_mode) == 0o600


def test_the_limit_is_one_to_five_hundred_and_total_counts_everything(pbt: Pbt) -> None:
    ready(pbt)
    body = log(pbt, "--limit", "1")
    assert (len(body["items"]), body["total"]) == (1, 2)
    assert body["items"][0]["kind"] == "enable"
    assert len(log(pbt, "--limit", "500")["items"]) == 2
    for bad in ("0", "501"):
        out = pbt("connectors", "log", "fake:main", "--limit", bad, "--json")
        assert out.code != 0
        assert out.json()["ok"] is False


def test_the_log_changes_nothing_and_reads_an_account_with_no_trail(pbt: Pbt, home: Path) -> None:
    body = log(pbt)
    assert body == {"key": "fake:main", "items": [], "total": 0}
    ready(pbt)
    before = {p: p.stat().st_mtime_ns for p in (home / "connectors").rglob("*") if p.is_file()}
    log(pbt)
    after = {p: p.stat().st_mtime_ns for p in (home / "connectors").rglob("*") if p.is_file()}
    assert before == after


def test_an_unsafe_key_is_a_config_error(pbt: Pbt) -> None:
    out = pbt("connectors", "log", "../x:y", "--json")
    assert out.code != 0
    assert out.json()["error"]["code"] == "CONNECTOR_CONFIG"


def test_the_text_form_is_a_table(pbt: Pbt) -> None:
    ready(pbt)
    text = pbt("connectors", "log", "fake:main").stdout
    lines = text.splitlines()
    assert lines[0] == "fake:main"
    assert lines[2].split()[:3] == ["At", "Kind", "Actor"]
    assert lines[-1] == "2 of 2"
    assert "enable" in text and "sign_in" in text


def test_no_secret_is_in_the_log(pbt: Pbt) -> None:
    ready(pbt)
    out = pbt("connectors", "log", "fake:main", "--json")
    assert "S3CR3T-MARKER" not in out.stdout and "key-0123456789" not in out.stdout


def test_the_service_of_a_command_gets_the_actor_of_its_call(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready(pbt)
    call = runner.Call()
    env = runner.Env(call, home, "connectors halt")
    assert env.actor == "user"
    monkeypatch.setenv("VT_BOT_ID", "analyst")
    assert runner.Env(runner.Call(), home, "x").actor == "bot:analyst"
    assert runner.Env(runner.Call(actor="device:d_1"), home, "x").actor == "device:d_1"
    monkeypatch.setenv("VT_BOT_ID", "../Bad Id")
    assert runner.Env(runner.Call(), home, "x").actor == "bot:unknown"
    monkeypatch.delenv("VT_BOT_ID")
    assert cli._service(runner.Env(runner.Call(), home, "x"), actor="export").actor == "export"


def test_a_halt_from_the_gateway_with_a_device_token_and_a_resume_at_the_terminal(
    pbt: Pbt, home: Path
) -> None:
    ready(pbt)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="workstation", host="127.0.0.1", port=8765))
    with TestClient(app) as client:
        device_id, headers = pair(client, app, "Alex's Phone")
        halted = client.post(
            "/api/v1/cli",
            headers=headers,
            json={
                "argv": [
                    "connectors",
                    "halt",
                    "--reason",
                    "halted from Alex's Phone",
                    "--",
                    "fake:main",
                ]
            },
        )
        assert halted.status_code == 200
        assert halted.json()["ok"] is True, halted.json()
        refused = client.post(
            "/api/v1/cli", headers=headers, json={"argv": ["connectors", "log", "--", "fake:main"]}
        )
        assert refused.status_code == 403
        assert refused.json()["error"]["details"] == {
            "command": "connectors log",
            "reason": "command",
        }
    data(pbt("connectors", "resume", "fake:main", "--json"))
    body = log(pbt)
    by_kind = {item["kind"]: item for item in body["items"]}
    assert by_kind["halt"]["actor"] == f"device:{device_id}"
    assert by_kind["halt"]["reason"] == "halted from Alex's Phone"
    assert by_kind["resume"]["actor"] == "user"
    assert by_kind["enable"]["actor"] == "user"
    assert [item["kind"] for item in body["items"]][:2] == ["resume", "halt"]


def test_a_call_of_the_local_gateway_without_a_device_runs_as_the_user(
    pbt: Pbt, home: Path
) -> None:
    ready(pbt)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/cli", json={"argv": ["connectors", "halt", "--", "fake:main"]}
        )
        assert response.json()["ok"] is True
        shown = client.post(
            "/api/v1/cli", json={"argv": ["connectors", "log", "--", "fake:main"]}
        ).json()
    assert shown["schema"] == SCHEMA
    halt = next(item for item in shown["data"]["items"] if item["kind"] == "halt")
    assert halt["actor"] == "user"


def test_export_actions_confirm_runs_its_service_as_export(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextlib

    from vector_trading.services.export import act_send

    seen: dict[str, Any] = {}

    class Done:
        exit_code = 0
        text = "done"

        def to_dict(self) -> dict[str, Any]:
            return {}

    def spy(env: Any, work: Any, *, clock: Any = None, actor: str | None = None) -> Done:
        seen["actor"] = actor
        return Done()

    @contextlib.contextmanager
    def terminal(_: Any) -> Any:
        yield object()

    monkeypatch.setattr(cli, "_run", spy)
    monkeypatch.setattr(act_send, "open_terminal", terminal)
    pbt("export", "actions", "confirm", "p000000000000", "--json")
    assert seen == {"actor": "export"}
