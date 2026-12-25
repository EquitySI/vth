"""``vth nodes``: node identity, pairing a worker with a main, scopes (Spec 28 section 3.2, DIST-02).

Two homes on one machine: the worker's remote server is an app in process, and the main's client
reaches it through that app's transport (no socket). The TLS pin is checked against a real local
TLS server.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import shutil
import sqlite3
import ssl
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from vector_trading.cli.main import app as cli_app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.remote import node_client, nodes, remote_dir, server_json
from vector_trading.services.remote.tls import ensure_tls
from vector_trading.services.settings import load_settings

WORKER_URL = "http://127.0.0.1:8765"


def _cli(home: Path) -> Callable[..., Out]:
    runner = CliRunner()

    def run(*args: str) -> Out:
        result = runner.invoke(cli_app, [*args, "--home", str(home)])
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    return out.json()["data"]


def fail(out: Out) -> str:
    assert out.code != 0, out.stdout
    return str(out.json()["error"]["message"])


class Pair:
    """A worker home serving in remote mode and a main home whose calls reach it."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.worker_home = tmp_path / "worker"
        self.main_home = tmp_path / "main"
        for home in (self.worker_home, self.main_home):
            (home / "alphas").mkdir(parents=True)
        settings = load_settings({"VT_HOME": str(self.worker_home)}).ensure()
        self.app = create_app(settings, remote=RemoteConfig("worker-box", "127.0.0.1", 8765))
        self.client = TestClient(self.app, base_url=WORKER_URL)
        self.worker = _cli(self.worker_home)
        self.main = _cli(self.main_home)
        transport = self.client._transport
        self.reachable = True

        def factory(target: node_client.Target, fp: str | None, timeout: float) -> httpx.Client:
            if not self.reachable:
                raise httpx.ConnectError("refused")
            return httpx.Client(base_url=target.url, transport=transport)

        monkeypatch.setattr(node_client, "client_factory", factory)
        server_json.write_server_json(
            self.worker_home, {"host": "127.0.0.1", "port": 8765, "scheme": "http", "pid": 1}
        )
        monkeypatch.setattr(server_json, "is_server_live", lambda info, **kw: True)

    @property
    def state(self) -> RemoteState:
        state: RemoteState = self.app.state.remote
        return state

    def code(self) -> dict[str, Any]:
        return ok(self.worker("nodes", "pair-code", "--json"))

    def add(self) -> dict[str, Any]:
        code = self.code()
        return ok(self.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))


@pytest.fixture
def pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Pair]:
    made = Pair(tmp_path, monkeypatch)
    with made.client:
        yield made


def _audit(home: Path) -> list[dict[str, Any]]:
    path = remote_dir(home) / "audit.log"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# -- identity --------------------------------------------------------------------------------------


def test_a_home_gets_one_stable_identity(tmp_path: Path) -> None:
    first = nodes.identity(tmp_path)
    again = nodes.identity(tmp_path)
    assert first.node_id == again.node_id
    assert first.node_id.startswith("n_") and len(first.node_id) == 18
    key = remote_dir(tmp_path) / nodes.KEY_FILE
    assert key.stat().st_mode & 0o777 == 0o600
    signature = first.sign("nonce-123456789012")
    assert nodes.verify(first.public_key, first.node_id, "nonce-123456789012", signature)
    assert not nodes.verify(first.public_key, first.node_id, "another-nonce-00000", signature)
    other = nodes.identity(tmp_path / "other")
    assert not nodes.verify(other.public_key, first.node_id, "nonce-123456789012", signature)


def test_protocol_refusals_name_the_side_to_update(monkeypatch: pytest.MonkeyPatch) -> None:
    nodes.check_protocol(1, "worker", "main")
    with pytest.raises(nodes.VersionRefused, match=r"update the main$"):
        nodes.check_protocol(2, "worker", "main")
    with pytest.raises(nodes.VersionRefused, match=r"update the worker$"):
        nodes.check_protocol(0, "worker", "main")


def test_ready_reports_credentials(tmp_path: Path) -> None:
    home = tmp_path
    (home / "alphas").mkdir()
    run = _cli(home)
    data = ok(run("nodes", "ready", "--json"))
    assert data["node_id"] == nodes.identity(home).node_id
    assert (data["ready"], data["holds_credentials"], data["reasons"]) == (True, False, [])
    assert data["protocol"] == nodes.PROTOCOL
    assert (data["os"], data["capacity"]) == (nodes.os_name(), 1)
    (home / "connectors").mkdir()
    (home / "connectors" / "key").write_text("k")
    data = ok(run("nodes", "ready", "--json"))
    assert data["ready"] is False and data["holds_credentials"] is True
    assert data["reasons"] == ["this home holds venue credentials; a worker keeps none"]
    assert "not ready" in run("nodes", "ready").stdout


def test_ready_is_not_ready_while_bot_secrets_exist(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from vector_trading.services.bots.paths import secrets_key_file
    from vector_trading.services.bots.secrets import BotSecrets

    home = tmp_path
    (home / "alphas").mkdir()
    bot = home / "bots" / "ops"
    bot.mkdir(parents=True)
    stamp = "2026-11-22T05:00:00Z"
    (bot / "bot.json").write_text(
        json.dumps(
            {
                "schema": "vt.bot.v1",
                "id": "ops",
                "name": "Ops",
                "description": "",
                "kind": "bot",
                "enabled": True,
                "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
                "platform_access": "read",
                "created_at": stamp,
                "updated_at": stamp,
            }
        ),
        encoding="utf-8",
    )
    run = _cli(home)
    assert ok(run("nodes", "ready", "--json"))["ready"] is True
    secrets = BotSecrets(home, lambda: datetime(2026, 11, 22, tzinfo=UTC))
    secrets.set("ops", "FAKE_TOKEN", "fake-token-value")
    data = ok(run("nodes", "ready", "--json"))
    assert data["ready"] is False and data["holds_credentials"] is True
    assert data["reasons"] == ["this home holds bot secrets; a worker keeps none"]
    assert nodes.holds_credentials(home, {}) is True
    secrets.delete("ops", "FAKE_TOKEN")
    secrets_key_file(home / "bots").unlink()
    assert ok(run("nodes", "ready", "--json"))["ready"] is True
    assert nodes.holds_credentials(home, {"VT_BOT_SECRETS_KEY": "x"}) is True


# -- pairing --------------------------------------------------------------------------------------


def test_pair_code_needs_a_running_server(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    assert "no remote server is running" in fail(_cli(tmp_path)("nodes", "pair-code", "--json"))


def test_a_main_adds_checks_and_revokes_a_worker(pair: Pair) -> None:
    assert "plain http" in pair.worker("nodes", "pair-code").stdout
    code = pair.code()  # a new code ends the earlier one
    worker_id = nodes.identity(pair.worker_home).node_id
    assert code["node_id"] == worker_id
    assert code["url"] == WORKER_URL
    assert code["command"] == f"vth nodes add {WORKER_URL} --code {code['code']}"

    added = ok(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    assert added["id"] == worker_id
    assert (added["state"], added["revoked"], added["url"]) == ("connected", False, WORKER_URL)
    assert "token" not in added and "public_key" not in added
    # The worker sees the main as a device of platform and scope worker.
    devices = pair.state.store.devices()
    assert [(d.platform, d.scope, d.node_id) for d in devices] == [
        ("worker", "worker", nodes.identity(pair.main_home).node_id)
    ]

    listed = ok(pair.main("nodes", "list", "--json"))
    assert listed["node_id"] == nodes.identity(pair.main_home).node_id
    assert [n["id"] for n in listed["items"]] == [worker_id]
    status = ok(pair.main("nodes", "status", "--json"))["items"]
    assert status[0]["state"] == "connected"
    assert status[0]["report"]["node_id"] == worker_id
    ready = ok(pair.main("nodes", "ready", worker_id, "--json"))
    assert (ready["ready"], ready["state"]) == (True, "connected")

    # Offline is unverifiable, never stopped; the last good check stays.
    last_good = ok(pair.main("nodes", "list", "--json"))["items"][0]["verified"]
    pair.reachable = False
    down = ok(pair.main("nodes", "status", worker_id, "--json"))["items"][0]
    assert down["state"] == "unverifiable"
    assert "did not answer" in down["reason"]
    assert down["verified"] == last_good
    pair.reachable = True

    revoked = ok(pair.main("nodes", "revoke", worker_id, "--json"))
    assert revoked == {
        "node_id": worker_id,
        "revoked": True,
        "worker_confirmed": True,
        "jobs_cancelled": 0,
    }
    assert pair.state.store.devices()[0].revoked == 1
    assert ok(pair.main("nodes", "list", "--json"))["items"][0]["state"] == "revoked"
    assert nodes.node_store(pair.main_home).token(worker_id) is None
    assert ok(pair.main("nodes", "revoke", worker_id, "--json"))["revoked"] is False

    routes = [line["route"] for line in _audit(pair.main_home)]
    assert routes.count("node_add") == 1 and "node_revoke" in routes and "node_cli" in routes
    for home in (pair.main_home, pair.worker_home):
        text = (remote_dir(home) / "audit.log").read_text()
        assert code["code"] not in text and code["code"].replace("-", "") not in text


def test_a_worker_revoked_at_its_console_shows_revoked(pair: Pair) -> None:
    added = pair.add()
    device = pair.state.store.devices()[0]
    ok(pair.worker("remote", "revoke", device.id, "--json"))
    item = ok(pair.main("nodes", "status", added["id"], "--json"))["items"][0]
    assert item["state"] == "revoked"
    assert "no longer accepts" in item["reason"]


def _error(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stdout
    error: dict[str, Any] = out.json()["error"]
    return error


def test_a_wrong_code_and_a_phone_code_are_refused(pair: Pair) -> None:
    wrong = _error(pair.main("nodes", "add", WORKER_URL, "--code", "ABCD-EFGH", "--json"))
    assert (wrong["code"], wrong["details"]) == ("PAIR_CODE_WRONG", {"tries_left": 4})
    assert "4 tries left" in wrong["message"]
    phone = pair.state.store.create_code(ttl_seconds=300)
    # A code of another scope reads as wrong: it says no more about the code.
    other = _error(pair.main("nodes", "add", WORKER_URL, "--code", phone.code, "--json"))
    assert (other["code"], other["details"]) == ("PAIR_CODE_WRONG", {"tries_left": 3})
    assert pair.state.store.devices() == []


def test_a_copied_home_is_refused_and_unpaired(pair: Pair) -> None:
    key = remote_dir(pair.main_home) / nodes.KEY_FILE
    nodes.identity(pair.main_home)
    shutil.copy(key, remote_dir(pair.worker_home) / nodes.KEY_FILE)
    code = pair.code()
    message = fail(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    assert "a copy of this one" in message
    assert [d.revoked for d in pair.state.store.devices()] == [1]
    assert ok(pair.main("nodes", "list", "--json"))["items"] == []


def test_a_worker_added_twice_is_refused(pair: Pair) -> None:
    pair.add()
    code = pair.code()
    message = fail(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    assert "already added" in message
    assert [d.revoked for d in pair.state.store.devices()] == [1, 0]


def test_a_main_with_a_newer_protocol_is_refused_before_the_code_is_used(
    pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = pair.code()
    monkeypatch.setattr(nodes, "PROTOCOL", 2)
    message = fail(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    assert "update the worker" in message
    assert pair.state.store.pending_codes() == 1
    assert [line["code"] for line in _audit(pair.worker_home) if line["route"] == "pair"] == [
        "VERSION_MISMATCH"
    ]


def test_urls_and_fingerprints_are_checked(tmp_path: Path) -> None:
    (tmp_path / "alphas").mkdir()
    run = _cli(tmp_path)
    cases = {
        "http://192.168.1.20:8765": "plain http is allowed to this machine only",
        "https://192.168.1.20:8765/x": "no path",
        "https://user:pw@192.168.1.20:8765": "no login",
        "ftp://worker": "not a worker URL",
        "https://192.168.1.20:8765": "--fp is required",
    }
    for url, words in cases.items():
        assert words in fail(run("nodes", "add", url, "--code", "ABCD-EFGH", "--json")), url
    bad_fp = run("nodes", "add", "https://192.168.1.20:8765", "--code", "X", "--fp", "zz", "--json")
    assert "64 hex digits" in fail(bad_fp)
    assert "not found" in fail(run("nodes", "status", "n_0000000000000000", "--json"))


# -- the check, the answers of a refused code, clashes and reset-id (UX11-02) ----------------------


def test_add_check_reads_the_worker_and_keeps_nothing(pair: Pair) -> None:
    code = pair.code()
    seen = ok(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--check", "--json"))
    assert seen == {
        "url": WORKER_URL,
        "node_id": nodes.identity(pair.worker_home).node_id,
        "hostname": "worker-box",
        "version": seen["version"],
        "os": nodes.os_name(),
        "fingerprint": None,
        "code_seconds_left": seen["code_seconds_left"],
        "stored": False,
    }
    assert 0 < seen["code_seconds_left"] <= 300
    assert ok(pair.main("nodes", "list", "--json"))["items"] == []
    assert (pair.state.store.pending_codes(), pair.state.store.devices()) == (1, [])
    text = pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--check").stdout
    assert "Nothing was stored." in text and "worker-box" in text
    routes = [line["route"] for line in _audit(pair.main_home)]
    assert routes == ["node_check", "node_check"]
    assert pair.add()["id"] == seen["node_id"]  # a new code; the checked one still pairs too


def test_a_used_or_expired_code_and_the_lock_have_their_own_codes(
    pair: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ``retry_after`` counts down from the wrong code on, so the limiter's clock stands still.
    monkeypatch.setattr(pair.state.rate_limiter, "_clock", lambda: 1000.0)
    code = pair.code()
    ok(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    ok(pair.main("nodes", "revoke", nodes.identity(pair.worker_home).node_id, "--json"))
    used = _error(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    assert used["code"] == "PAIR_CODE_USED"
    late = pair.state.store.create_code(ttl_seconds=60, scope="worker")
    with sqlite3.connect(pair.state.store.path) as conn:
        conn.execute(
            "UPDATE pair_codes SET expires = '2020-01-01T00:00:00Z' WHERE id = ?", (late.id,)
        )
    expired = _error(
        pair.main("nodes", "add", WORKER_URL, "--code", late.code, "--check", "--json")
    )
    assert expired["code"] == "PAIR_CODE_EXPIRED"
    for _ in range(3):
        _error(pair.main("nodes", "add", WORKER_URL, "--code", "ABCD-EFGH", "--json"))
    locked = _error(pair.main("nodes", "add", WORKER_URL, "--code", "ABCD-EFGH", "--json"))
    assert (locked["code"], locked["details"]) == ("PAIR_RATE_LIMITED", {"retry_after": 60})


def test_clashing_node_ids_are_refused_with_their_codes(pair: Pair) -> None:
    added = pair.add()
    code = pair.code()
    twice = _error(pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--json"))
    assert twice["code"] == "ALREADY_PAIRED"
    assert twice["details"] == {"node_id": added["id"], "worker": added["name"], "url": WORKER_URL}
    with sqlite3.connect(nodes.node_store(pair.main_home)._store.path) as conn:
        conn.execute("UPDATE nodes SET url = 'http://127.0.0.1:9999'")
    code = pair.code()
    check = _error(
        pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--check", "--json")
    )
    assert check["code"] == "NODE_ID_CLASH"
    assert check["details"]["url"] == "http://127.0.0.1:9999"
    assert "vth nodes reset-id" in check["message"]


def test_reset_id_is_refused_while_paired_and_gives_a_new_id(pair: Pair) -> None:
    added = pair.add()
    refused = fail(pair.worker("nodes", "reset-id", "--json"))
    assert "a main is paired with this home" in refused
    assert "is a main with workers" in fail(pair.main("nodes", "reset-id", "--json"))
    ok(pair.main("nodes", "revoke", added["id"], "--json"))
    changed = ok(pair.worker("nodes", "reset-id", "--json"))
    assert changed["was"] == added["id"]
    assert changed["node_id"] == nodes.identity(pair.worker_home).node_id != added["id"]
    assert pair.add()["id"] == changed["node_id"]


# -- names and the facts of the last ready report (UX11-01) ---------------------------------------


def _other_worker(home: Path, name: str) -> str:
    """A second active worker in the main's store, as if added earlier."""
    other = {
        "id": "n_00000000000000aa",
        "name": name,
        "url": "http://127.0.0.1:9999",
        "fingerprint": None,
        "public_key": "k",
        "device_id": "d_other",
        "version": "1.0",
        "protocol": 1,
    }
    return str(nodes.node_store(home).add(other, "t" * 43)["id"])


def test_a_worker_is_added_with_a_name_and_renamed(pair: Pair) -> None:
    other = _other_worker(pair.main_home, "gpu-box")
    code = pair.code()
    taken = pair.main(
        "nodes", "add", WORKER_URL, "--code", code["code"], "--name", "GPU-box", "--json"
    )
    assert taken.code == 1 and taken.json()["error"]["code"] == "NAME_TAKEN"
    assert taken.json()["error"]["details"] == {"name": "GPU-box", "node_id": other}
    assert pair.state.store.pending_codes() == 1  # refused before the worker was dialed
    added = ok(
        pair.main("nodes", "add", WORKER_URL, "--code", code["code"], "--name", "lab", "--json")
    )
    assert added["name"] == "lab"

    renamed = ok(pair.main("nodes", "rename", added["id"], "--name", " lab 2 ", "--json"))
    assert (renamed["id"], renamed["name"]) == (added["id"], "lab 2")
    assert "public_key" not in renamed and "last_ready" not in renamed
    assert "Renamed" in pair.main("nodes", "rename", added["id"], "--name", "lab 3").stdout
    clash = pair.main("nodes", "rename", added["id"], "--name", "GPU-BOX", "--json")
    assert clash.json()["error"]["code"] == "NAME_TAKEN"
    names = {n["id"]: n["name"] for n in ok(pair.main("nodes", "list", "--json"))["items"]}
    assert names == {added["id"]: "lab 3", other: "gpu-box"}
    assert "1 to 64" in fail(pair.main("nodes", "rename", added["id"], "--name", "", "--json"))
    assert "not found" in fail(
        pair.main("nodes", "rename", "n_0000000000000000", "--name", "x", "--json")
    )
    ok(pair.main("nodes", "revoke", added["id"], "--json"))
    assert "revoked" in fail(pair.main("nodes", "rename", added["id"], "--name", "y", "--json"))
    # A revoked worker's name is free again.
    assert ok(pair.main("nodes", "rename", other, "--name", "lab 3", "--json"))["name"] == "lab 3"


def test_a_worker_whose_host_name_is_taken_gets_the_end_of_its_id(pair: Pair) -> None:
    _other_worker(pair.main_home, "worker-box")
    added = pair.add()
    assert added["name"] == f"worker-box-{added['id'][-4:]}"


def test_the_list_keeps_the_facts_of_the_last_ready_report(pair: Pair) -> None:
    added = pair.add()
    fresh = ok(pair.main("nodes", "list", "--json"))["items"][0]
    assert (fresh["facts"], fresh["facts_current"], fresh["spool"]) == (None, False, None)
    assert (fresh["os"], fresh["capacity"], fresh["last_ready_at"]) == (None, 1, None)

    checked = ok(pair.main("nodes", "status", added["id"], "--json"))["items"][0]
    facts = checked["facts"]
    assert facts["version"] == checked["version"]
    assert facts["protocol"] == {"min": nodes.MIN_PROTOCOL, "max": nodes.MAX_PROTOCOL}
    assert facts["os"] == nodes.os_name() == checked["os"]
    assert isinstance(facts["datasets"], int) and isinstance(facts["plugins"], int)
    assert checked["spool"] == {"count": 0, "bytes": 0, "cap": 4 << 30}
    assert checked["facts_current"] is True and checked["capacity"] == 1
    seen = checked["last_ready_at"]
    assert seen is not None

    pair.reachable = False
    down = ok(pair.main("nodes", "status", added["id"], "--json"))["items"][0]
    assert down["state"] == "unverifiable"
    assert (down["facts"], down["last_ready_at"]) == (facts, seen)
    assert down["facts_current"] is False
    listed = ok(pair.main("nodes", "list", "--json"))["items"][0]
    assert (listed["facts"], listed["facts_current"], listed["os"]) == (facts, False, facts["os"])


# -- the TLS pin ----------------------------------------------------------------------------------


@pytest.fixture
def tls_server(tmp_path: Path) -> Iterator[tuple[int, str]]:
    cert = ensure_tls(tmp_path, ["127.0.0.1"])

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b'{"pong": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert.cert_path, cert.key_path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], cert.fingerprint
    finally:
        server.shutdown()
        server.server_close()


def test_the_pin_trusts_only_the_shown_certificate(tls_server: tuple[int, str]) -> None:
    port, fingerprint = tls_server
    target = node_client.parse_target(f"https://127.0.0.1:{port}")
    with node_client._default_client(target, fingerprint, 5.0) as client:
        assert client.get("/").json() == {"pong": True}
    other = hashlib.sha256(b"another certificate").hexdigest()
    with pytest.raises(node_client.ConfigError, match="not the pinned"):
        node_client._default_client(target, other, 5.0)
