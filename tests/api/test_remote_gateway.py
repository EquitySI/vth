"""Tests for remote gateway: scope checks, stdin refusal, stream limits, owner cancel, and revocation watcher (Spec 30 §3.9, §8.1)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.models import Environment
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.content import BotContent
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.paths import lock_path
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.scopes import check_bot
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.remote import node_client, nodes
from vector_trading.services.remote.scopes import MOBILE
from vector_trading.services.settings import load_settings


def _pair_device(client: TestClient, app: Any, name: str = "Alex's Phone") -> tuple[str, str]:
    state: RemoteState = app.state.remote
    pcode = state.store.create_code(ttl_seconds=300)
    resp = client.post(
        "/api/v1/remote/pair",
        json={"code": pcode.code, "device_name": name, "platform": "ios"},
    )
    assert resp.status_code == 200
    data = resp.json()
    return data["device_id"], data["token"]


def test_cli_commands_catalog_filtered_in_remote_mode(tmp_path: Path) -> None:
    """GET /api/v1/cli/commands in remote mode returns only the allowed mobile scope commands."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.get("/api/v1/cli/commands", headers=headers)
        assert resp.status_code == 200
        items = resp.json()
        names = {item["name"] for item in items}

        # Every returned command must be in MOBILE allow-list
        assert names <= set(MOBILE.keys())
        # Refused commands must NOT be present
        assert "backtest" not in names
        assert "runs delete" not in names
        assert "signal" not in names
        assert "paper start" not in names


def test_scope_enforcement_and_forbidden_command_bodies(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Allowed command runs
        r1 = client.post("/api/v1/cli", headers=headers, json={"argv": ["version", "--json"]})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1.get("ok") is True

        # 2. Refused command gives 403 FORBIDDEN_COMMAND (command)
        r2 = client.post(
            "/api/v1/cli", headers=headers, json={"argv": ["backtest", "--alpha", "x"]}
        )
        assert r2.status_code == 403
        b2 = r2.json()
        assert b2["error"]["kind"] == "FORBIDDEN_COMMAND"
        assert b2["error"]["message"] == "'backtest' is not allowed from a phone (command)"
        assert b2["error"]["details"] == {"command": "backtest", "reason": "command"}

        # 3. Unlisted option gives 403 FORBIDDEN_COMMAND (option)
        r3 = client.post(
            "/api/v1/cli",
            headers=headers,
            json={"argv": ["paper", "status", "--db", str(tmp_path / "paper.db")]},
        )
        assert r3.status_code == 403
        b3 = r3.json()
        assert b3["error"]["kind"] == "FORBIDDEN_COMMAND"
        assert b3["error"]["message"] == "'paper status' is not allowed from a phone (option)"
        assert b3["error"]["details"] == {
            "command": "paper status",
            "reason": "option",
            "option": "--db",
        }


def test_stdin_refusal_in_remote_mode(tmp_path: Path) -> None:
    """Request with non-null stdin is refused with 403 reason 'stdin' (Spec 30 §3.9)."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}

        # POST /cli with stdin
        r1 = client.post(
            "/api/v1/cli",
            headers=headers,
            json={"argv": ["runs", "list"], "stdin": "some input"},
        )
        assert r1.status_code == 403
        b1 = r1.json()
        assert b1["error"]["kind"] == "FORBIDDEN_COMMAND"
        assert b1["error"]["message"] == "this command is not allowed from a phone (stdin)"
        assert b1["error"]["details"] == {"command": "", "reason": "stdin"}

        # POST /cli/stream with stdin
        r2 = client.post(
            "/api/v1/cli/stream",
            headers=headers,
            json={"argv": ["runs", "list"], "stdin": "some input"},
        )
        assert r2.status_code == 403
        b2 = r2.json()
        assert b2["error"]["kind"] == "FORBIDDEN_COMMAND"
        assert b2["error"]["details"] == {"command": "", "reason": "stdin"}


def test_stream_limit_four_per_device(tmp_path: Path) -> None:
    """A device may have at most 4 streaming calls; the 5th gets 429 TOO_MANY_CALLS (Spec 30 §3.9)."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        dev_id, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}
        st: RemoteState = app.state.remote

        # Simulate 4 running streams for this device
        with st.lock:
            st.active_device_streams[dev_id] = {"c_0001", "c_0002", "c_0003", "c_0004"}

        # 5th stream gets 429 TOO_MANY_CALLS
        resp = client.post(
            "/api/v1/cli/stream",
            headers=headers,
            json={"argv": ["runs", "list"]},
        )
        assert resp.status_code == 429
        body = resp.json()
        assert body["error"]["kind"] == "TOO_MANY_CALLS"
        assert (
            body["error"]["message"]
            == "this phone already has 4 commands running; wait for one to finish"
        )
        assert body["error"]["details"] == {"limit": "4"}


def test_call_owner_cancel_rules(tmp_path: Path) -> None:
    """Cancel by owner cancels; cancel by another device or unknown id returns 200 cancelled: false (Spec 30 §3.9)."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        dev1_id, token1 = _pair_device(client, app, name="Device 1")
        _dev2_id, token2 = _pair_device(client, app, name="Device 2")
        headers1 = {"Authorization": f"Bearer {token1}"}
        headers2 = {"Authorization": f"Bearer {token2}"}

        st: RemoteState = app.state.remote
        call_id = "c_testcall01"
        from vector_trading import _core

        mock_token = _core.CancelToken()

        with st.lock:
            st.call_owners[call_id] = dev1_id
            st.call_tokens[call_id] = mock_token

        # 1. Device 2 tries to cancel Device 1's call: returns 200 {"cancelled": false}
        r_other = client.post(f"/api/v1/cli/{call_id}/cancel", headers=headers2)
        assert r_other.status_code == 200
        assert r_other.json() == {"call_id": call_id, "cancelled": False}
        assert not mock_token.cancelled

        # 2. Cancel unknown call_id: returns 200 {"cancelled": false}
        r_unknown = client.post("/api/v1/cli/c_unknown123/cancel", headers=headers1)
        assert r_unknown.status_code == 200
        assert r_unknown.json() == {"call_id": "c_unknown123", "cancelled": False}

        # 3. Owner Device 1 cancels call: returns 200 {"cancelled": true}
        r_owner = client.post(f"/api/v1/cli/{call_id}/cancel", headers=headers1)
        assert r_owner.status_code == 200
        assert r_owner.json() == {"call_id": call_id, "cancelled": True}
        assert mock_token.cancelled


def test_revocation_cancels_running_stream(tmp_path: Path) -> None:
    """While a streaming call runs, revoking the device cancels its cancel token within 2 s (Spec 30 §3.9)."""
    import threading

    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        dev_id, _token = _pair_device(client, app, name="Stream Device")
        st: RemoteState = app.state.remote

        from vector_trading import _core

        stream_token = _core.CancelToken()
        call_id = "c_stream_watch"

        with st.lock:
            st.call_owners[call_id] = dev_id
            st.call_tokens[call_id] = stream_token
            st.active_device_streams.setdefault(dev_id, set()).add(call_id)

        stop_watcher = threading.Event()

        # Start the watcher thread exactly as cli.py stream does
        def watcher() -> None:
            while not stop_watcher.wait(timeout=0.2):  # Fast polling for test
                with st.store._lock, st.store._connect() as conn:
                    cur = conn.execute("SELECT revoked FROM devices WHERE id = ?", (dev_id,))
                    row = cur.fetchone()
                    if row is None or int(row[0]) == 1:
                        stream_token.cancel()
                        break

        t = threading.Thread(target=watcher, daemon=True)
        t.start()

        try:
            assert not stream_token.cancelled
            # Revoke device
            st.store.revoke(dev_id)
            # Within 1-2s watcher detects revocation and cancels token
            t.join(timeout=2.0)
            assert stream_token.cancelled
        finally:
            stop_watcher.set()


class _Updater:
    """Stands in for the updater: records each call, never reaches the network."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def check_update(self, http: Any, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("check", kwargs))
        return {
            "current_version": "1.0.0",
            "latest_version": "1.0.0",
            "update_available": False,
            "install_mode": "wheel",
            "release_url": None,
            "published_at": None,
            "notes": "",
            "assets": [],
        }

    def install_update(self, http: Any, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("install", kwargs))
        return {
            "updated": False,
            "version": "1.0.0",
            "restart_required": False,
            "install_mode": "wheel",
            "message": "Already up to date (1.0.0).",
        }


def test_phone_cannot_install_a_prerelease(tmp_path: Path, monkeypatch: Any) -> None:
    """``update install --prerelease`` from the phone: 403 ``option``, the updater never runs.

    The options the app sends (``--force --ndjson``) still reach the updater, without a
    pre-release (Spec 30 §4.1, §4.3).
    """
    from vector_trading.services import updater

    fake = _Updater()
    monkeypatch.setattr(updater, "check_update", fake.check_update)
    monkeypatch.setattr(updater, "install_update", fake.install_update)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    with TestClient(app) as client:
        _, token = _pair_device(client, app)
        headers = {"Authorization": f"Bearer {token}"}

        for route in ("/api/v1/cli", "/api/v1/cli/stream"):
            for argv in (
                ["update", "install", "--prerelease"],
                ["update", "install", "--force", "--ndjson", "--prerelease"],
                ["update", "check", "--force", "--prerelease"],
            ):
                resp = client.post(route, headers=headers, json={"argv": argv})
                assert resp.status_code == 403, (route, argv, resp.text)
                body = resp.json()
                assert body["error"]["kind"] == "FORBIDDEN_COMMAND"
                command = " ".join(argv[:2])
                assert body["error"]["message"] == (
                    f"'{command}' is not allowed from a phone (option)"
                )
                assert body["error"]["details"] == {
                    "command": command,
                    "reason": "option",
                    "option": "--prerelease",
                }
        assert fake.calls == []

        refusals = [
            json.loads(line)
            for line in app.state.remote.audit_log.path.read_text().splitlines()
            if '"FORBIDDEN_COMMAND"' in line
        ]
        assert len(refusals) == 6
        assert {row["reason"] for row in refusals} == {"option"}

        resp = client.post(
            "/api/v1/cli/stream",
            headers=headers,
            json={"argv": ["update", "install", "--force", "--ndjson"]},
        )
        assert resp.status_code == 200
        events = [json.loads(line) for line in resp.text.splitlines() if line]
        assert events[-1]["event"] == "result"
        kind, kwargs = fake.calls[-1]
        assert kind == "install"
        assert kwargs["include_prerelease"] is False
        assert kwargs["force"] is True


# -- setting up agents from the phone (Spec 30 section 4.1, D-150) --------------------------------

NOW = datetime(2026, 12, 26, 5, 0, tzinfo=UTC)
Call = Callable[..., Any]


@pytest.fixture
def phone(tmp_path: Path) -> Iterator[Call]:
    """A paired phone at a scratch home with the chief of staff and the agent ``scout``."""
    BotStore(tmp_path, lambda: NOW).create("scout", name="Scout")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(app) as client:
        _, token = _pair_device(client, app)

        def call(*argv: str, status: int = 200, **body: Any) -> Any:
            answer = client.post(
                body.pop("route", "/api/v1/cli"),
                headers={"Authorization": f"Bearer {token}"},
                json={"argv": list(argv), **body},
            )
            assert answer.status_code == status, answer.text
            return json.loads(answer.text.splitlines()[-1])  # a stream ends with the envelope

        yield call


def _agents(home: Path) -> list[str]:
    return [item["id"] for item in BotStore(home, lambda: NOW).list()]


def _refused(answer: Any) -> tuple[str, str]:
    error = answer["error"]
    return error.get("kind") or error["code"], error["details"]["reason"]


def test_an_agent_made_from_a_phone_has_no_account_secret_command_or_argument(
    phone: Call, tmp_path: Path
) -> None:
    """PHR-R3: and it is refused an order on a live account like every other agent."""
    at = datetime(2026, 12, 24, tzinfo=UTC)
    FileStore(tmp_path / "connectors", env={}).save(
        AccountDocument("binance", "main", Environment.LIVE, created_at=at, updated_at=at)
    )
    made = phone("bots", "create", "--name", "Back Tester", "--template", "backtester")["data"]

    assert (made["id"], made["template"]) == ("back-tester", "backtester")
    assert made["harness"]["extra_args"] == []
    assert made["platform_access"] == "read"  # the template's
    assert _agents(tmp_path) == ["father", "back-tester", "scout"]
    folder = tmp_path / "bots" / "back-tester"
    names = [path.name for path in folder.rglob("*")]
    assert not [name for name in names if "secret" in name or "command" in name]

    argv = ["connectors", "submit", "binance:main", "--order", "-", "--live"]
    bot = BotStore(tmp_path, lambda: NOW).get("back-tester")
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_bot(argv, bot, origin=origin)

    refused = phone("bots", "create", "--arg", "--yolo", "--name", "Other", status=403)
    assert _refused(refused) == ("FORBIDDEN_COMMAND", "option")
    refused = phone("bots", "edit", "--platform-access", "none", "--", "scout", status=403)
    assert _refused(refused) == ("FORBIDDEN_COMMAND", "option")
    refused = phone("bots", "create", "scout2", status=403)
    assert _refused(refused) == ("FORBIDDEN_COMMAND", "positional")
    assert len(_agents(tmp_path)) == 3


def test_a_phone_changes_an_agent(phone: Call, tmp_path: Path) -> None:
    """PHR-R2 at the gateway: the answers of the other rows."""
    assert phone("bots", "templates", "list")["data"]["items"]
    edited = phone("bots", "edit", "--name", "Ranger", "--model", "haiku", "--", "scout")["data"]
    assert (edited["name"], edited["harness"]["model"]) == ("Ranger", "haiku")
    cleared = phone("bots", "edit", "--clear-model", "--", "scout")["data"]
    assert cleared["harness"]["model"] is None
    assert phone("bots", "disable", "--", "scout")["data"]["enabled"] is False
    assert phone("bots", "enable", "--", "scout")["data"]["enabled"] is True
    skill = phone("bots", "skills", "list", "--", "scout")["data"]["items"][0]["name"]
    assert phone("bots", "skills", "show", "--", "scout", skill)["ok"] is True
    for word in ("disable", "enable"):
        assert phone("bots", "skills", word, "--", "scout", skill)["ok"] is True
    for word, on in (("pause", False), ("resume", True)):
        answer = phone("bots", "schedules", word, "--all")["data"]
        assert (answer["scope"], answer["scheduler_enabled"]) == ("all", on)


def test_a_delete_from_a_phone_keeps_the_agent_and_its_schedules_in_the_trash(
    phone: Call, tmp_path: Path
) -> None:
    """PHR-R4: nothing is destroyed, the chief stays, and a running turn is waited for."""
    BotStore(tmp_path, lambda: NOW).create("analyst", name="Analyst")
    schedules = ScheduleStore(tmp_path, lambda: NOW)
    for name in ("daily", "weekly"):
        schedules.add(
            "scout", name, prompt="Report.\n", trigger=TriggerInput(cron="0 8 * * *", tz="UTC")
        )
    assert phone("bots", "schedules", "list", "--", "scout")["data"]["total"] == 2

    refused = phone("bots", "delete", "--purge", "--", "scout", status=403)
    assert _refused(refused) == ("FORBIDDEN_COMMAND", "option")
    assert phone("bots", "delete", "--", "father")["error"]["code"] == "BOT_FORBIDDEN"
    running = FileLock(lock_path(tmp_path / "bots", "run-scout"))
    assert running.try_acquire()
    assert phone("bots", "delete", "--", "scout")["error"]["code"] == "SCHEDULE_BUSY"
    running.release()
    assert len(_agents(tmp_path)) == 3

    gone = phone("bots", "delete", "--", "scout")["data"]
    assert gone["purged"] is False
    assert _agents(tmp_path) == ["father", "analyst"]
    trash = tmp_path / gone["trash"]
    assert [path.name for path in (tmp_path / "bots" / ".trash").iterdir()] == [trash.name]
    kept = "".join(
        path.read_text(encoding="utf-8") for path in trash.rglob("*.json") if path.is_file()
    )
    assert '"daily"' in kept and '"weekly"' in kept
    assert phone("bots", "schedules", "list")["data"]["total"] == 0  # none is left to fire


def test_a_call_sent_again_with_its_request_id_acts_once(phone: Call, tmp_path: Path) -> None:
    """PHR-R7."""
    argv = ("bots", "create", "--name", "Ranger")
    first = phone(*argv, request_id="tap-0001")
    again = phone(*argv, request_id="tap-0001")
    assert first["data"]["id"] == again["data"]["id"] == "ranger"
    assert _agents(tmp_path) == ["father", "ranger", "scout"]

    other = phone(*argv, request_id="tap-0002")
    assert other["data"]["id"] != "ranger"
    assert len(_agents(tmp_path)) == 4


# -- the two rows with standard input (Spec 30 section 3.9, D-150) ---------------------------------

ROUTES = pytest.mark.parametrize("route", ["/api/v1/cli", "/api/v1/cli/stream"])
SET_SOUL = ("bots", "soul", "set", "--", "scout", "-")


@ROUTES
def test_a_text_reaches_its_command_up_to_the_byte_limit(
    phone: Call, tmp_path: Path, route: str
) -> None:
    """PHR-R9."""
    soul = tmp_path / "bots" / "scout" / "SOUL.md"
    text = "\U0001f600" * 4_095 + "abc\n"
    assert len(text.encode()) == 16_384
    assert phone(*SET_SOUL, stdin=text, route=route)["ok"] is True
    assert soul.read_bytes() == text.encode()

    over = phone(*SET_SOUL, stdin="a" + text, route=route, status=403)
    assert over["error"]["details"] == {"command": "bots soul set", "reason": "size"}
    other = phone("runs", "list", stdin="x", route=route, status=403)
    assert other["error"]["details"] == {"command": "", "reason": "stdin"}
    show = phone("bots", "soul", "show", "--", "scout", stdin="x", route=route, status=403)
    assert show["error"]["details"]["reason"] == "stdin"
    assert soul.read_bytes() == text.encode()


@ROUTES
def test_a_missing_text_never_empties_a_file(phone: Call, tmp_path: Path, route: str) -> None:
    """PHR-R10."""
    text = "a" * 119 + "\n"
    phone(*SET_SOUL, stdin=text, route=route)
    refused = phone(*SET_SOUL, route=route, status=403)
    assert refused["error"]["details"] == {"command": "bots soul set", "reason": "stdin"}
    null = phone(*SET_SOUL, stdin=None, route=route, status=403)
    assert null["error"]["details"]["reason"] == "stdin"
    assert (tmp_path / "bots" / "scout" / "SOUL.md").read_text(encoding="utf-8") == text


def test_a_phone_adds_a_task_and_never_a_command_or_a_file(phone: Call) -> None:
    """PHR-R11."""
    add = ("bots", "schedules", "add", "--name", "Morning check")

    def count() -> int:
        return int(phone("bots", "schedules", "list", "--", "scout")["data"]["total"])

    preview = phone("bots", "schedules", "preview", "--every", "1h", "--count", "3")["data"]
    assert len(preview["next_runs"]) == 3
    long = phone(*add, "--every", "1h", "--", "scout", "-", stdin="a" * 8_001)
    assert long["error"]["code"] == "SCHEDULE_INVALID"
    for extra in (
        ("--command", "login"), ("--prompt-file", "a.md"), ("--cron", "0 9 * * *"),
        ("--on", "w1"), ("--harness", "codex"), ("--timeout", "4h"),
    ):  # fmt: skip
        refused = phone(*add, *extra, "--", "scout", "-", stdin="Report.", status=403)
        assert _refused(refused) == ("FORBIDDEN_COMMAND", "option")
    assert count() == 0

    text = "- " + "a" * 7_998
    made = phone(*add, "--every", "1h", "--", "scout", "-", stdin=text)["data"]
    assert (made["name"], count()) == ("Morning check", 1)


def test_a_soul_that_changed_at_the_pc_is_not_overwritten_unseen(
    phone: Call, tmp_path: Path
) -> None:
    """PHR-R12."""
    shown = phone("bots", "soul", "show", "--", "scout")["data"]["sha256"]
    match = ("bots", "soul", "set", "--if-match")
    saved = phone(*match, shown, "--", "scout", "-", stdin="From the phone.\n")["data"]
    BotContent(BotStore(tmp_path, lambda: NOW)).soul_set("scout", "From the PC.\n")
    stale = phone(*match, saved["sha256"], "--", "scout", "-", stdin="Again.\n")
    assert stale["error"]["code"] == "BOT_CONFLICT"
    soul = tmp_path / "bots" / "scout" / "SOUL.md"
    assert soul.read_text(encoding="utf-8") == "From the PC.\n"


@ROUTES
def test_a_phone_sets_up_the_other_agents_and_not_the_chief_or_a_head(
    phone: Call, tmp_path: Path, route: str
) -> None:
    """PHR-R16: the chief's soul and schedules are set at the PC, and so are a department head's."""
    store = BotStore(tmp_path, lambda: NOW)
    store.ensure_father()
    store.create("lead", name="Lead")
    desk = Departments(store.root, lambda: NOW)
    desk.create("research", name="Research")
    desk.add_member("research", "lead")
    desk.add_member("research", "scout")
    desk.edit("research", head="lead")
    names = ("father", "lead", "scout")
    files = {name: store.root / name / "SOUL.md" for name in names}
    before = {name: path.read_bytes() for name, path in files.items()}
    add = ("bots", "schedules", "add", "--name", "Morning", "--every", "1h", "--")

    for name in ("father", " Father ", "lead", "LEAD"):
        for line in (SET_SOUL[:4], add):
            for body in ({"stdin": "Privateword.\n"}, {}, {"request_id": "tap-0001", "stdin": "x"}):
                refused = phone(*line, name, "-", route=route, status=403, **body)["error"]
                assert (refused["kind"], refused["details"]["reason"]) == (
                    "FORBIDDEN_COMMAND",
                    "agent",
                )
                assert "at the PC" in refused["message"]
    assert {name: path.read_bytes() for name, path in files.items()} == before
    assert phone("bots", "schedules", "list")["data"]["total"] == 0
    held = [p for p in tmp_path.rglob("*") if p.is_file() and b"Privateword" in p.read_bytes()]
    assert held == []
    lines = (tmp_path / "remote" / "audit.log").read_text(encoding="utf-8").splitlines()
    assert sum(json.loads(line).get("reason") == "agent" for line in lines) == 24

    assert phone(*SET_SOUL, stdin="Brief.\n", route=route)["ok"] is True
    assert phone(*add, "scout", "-", stdin="Report.", route=route)["ok"] is True


# -- "Run on" from a laptop: four rights, and none for a phone or an agent (Spec 28 section 3.2) ---

WORKER_URL = "https://10.77.1.9:8799"
RUN_ON = (
    ["jobs", "places", "setup", "--alpha", "sample_momentum", "--dataset", "sample_panel"],
    ["alphas", "setup", "sample_momentum", "--dataset", "sample_panel"],
    ["data", "list", "--all"],
    ["metrics", "list"],
)


@pytest.fixture
def main_with_worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A main with an alpha, a dataset and one worker that answers and lacks the dataset."""
    alpha = Path(__file__).resolve().parents[2] / "alphas" / "sample_momentum.py"
    (tmp_path / "alphas").mkdir()
    shutil.copy(alpha, tmp_path / "alphas")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    with TestClient(create_app(settings)) as console:
        made = console.post("/api/v1/cli", json={"argv": ["data", "sample", "--bars", "50"]})
        assert made.json()["ok"] is True, made.text
    node_id = "n_0123456789abcdef"
    nodes.node_store(tmp_path).add(
        {
            "id": node_id,
            "name": "worker-box",
            "url": WORKER_URL,
            "fingerprint": "aa" * 32,
            "public_key": "PUBLIC-KEY",
            "device_id": "d_worker",
            "version": "1.0.0",
            "protocol": nodes.PROTOCOL,
        },
        "WORKER-TOKEN",
    )
    report = {
        "node_id": node_id,
        "protocol": nodes.PROTOCOL,
        "reasons": [],
        "accepts": ["alphas setup"],
        "datasets": [{"id": "other_panel", "fingerprint": "vt1:ff", "size_bytes": 1}],
        "plugins": [{"name": "vth-src-other", "version": "9.9.9"}],
        "spool": {"running": 0},
        "capacity": 1,
    }
    monkeypatch.setattr(node_client, "call", lambda *args: {"ok": True, "data": report})
    return tmp_path


@contextmanager
def _seat(home: Path, scope: str, platform: str) -> Iterator[Call]:
    """The gateway as a device of ``scope`` calls it."""
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    app = create_app(settings, remote=RemoteConfig("workstation", "127.0.0.1", 8765))
    with TestClient(app) as client:
        code = app.state.remote.store.create_code(ttl_seconds=300, scope=scope)
        body = {"code": code.code, "device_name": "Device", "platform": platform}
        token = client.post("/api/v1/remote/pair", json=body).json()["token"]

        def call(argv: list[str], status: int = 200) -> dict[str, Any]:
            headers = {"Authorization": f"Bearer {token}"}
            answer = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
            assert answer.status_code == status, answer.text
            found: dict[str, Any] = answer.json()
            return found

        yield call


def test_a_laptop_gets_the_answers_of_run_on_that_the_console_gets(main_with_worker: Path) -> None:
    settings = load_settings({"VT_HOME": str(main_with_worker)}).ensure()
    console_answers = []
    with TestClient(create_app(settings)) as console:
        for argv in RUN_ON:
            console_answers.append(console.post("/api/v1/cli", json={"argv": argv}).json())
    with _seat(main_with_worker, "operator", "desktop") as laptop:
        for argv, here in zip(RUN_ON, console_answers, strict=True):
            there = laptop(argv)
            assert there["ok"] is True, there
            assert (there["schema"], there["data"]) == (here["schema"], here["data"]), argv
        places = laptop(RUN_ON[0])
        (worker,) = places["data"]["workers"]
        assert worker["missing_dataset"]["sent"] is True
        whole = json.dumps(places)
        kept = (WORKER_URL, "10.77.1.9", "aa" * 32, "PUBLIC-KEY", "WORKER-TOKEN", "other_panel")
        for word in (*kept, "vth-src-other", str(main_with_worker)):
            assert word not in whole
        # the laptop still may not touch the workers themselves
        for argv in (["nodes", "list"], ["nodes", "ready"], ["jobs", "retry", "jb_000000000000"]):
            assert laptop(argv, 403)["error"]["kind"] == "FORBIDDEN_COMMAND"


def test_a_phone_gets_none_of_the_rights_of_run_on(main_with_worker: Path) -> None:
    with _seat(main_with_worker, "mobile", "ios") as phone:
        for argv in RUN_ON:
            path = " ".join(argv[:2])
            why = {"command": path, "reason": "command"}
            if path == "data list":  # the phone reads the datasets it has, not every market
                why = {"command": path, "reason": "option", "option": "--all"}
            refused = phone(argv, 403)
            assert refused["error"].pop("request_id").startswith("q_")
            assert refused["error"] == {
                "kind": "FORBIDDEN_COMMAND",
                "message": f"'{path}' is not allowed from a phone ({why['reason']})",
                "details": why,
                "problems": [],
            }
            assert set(refused) == {"error"}


OPTIMIZE = ["optimize", "--alpha", "sample_momentum", "--dataset", "sample_panel", "--preview"]
SETUP = ["alphas", "setup", "sample_momentum", "--dataset", "sample_panel"]


def _twice(argv: list[str], option: str, *values: str) -> list[str]:
    return [*argv, *(word for value in values for word in (option, value))]


def test_a_laptop_gives_one_param_and_one_grid_for_each_parameter(main_with_worker: Path) -> None:
    with _seat(main_with_worker, "operator", "desktop") as laptop:
        grids = _twice(OPTIMIZE, "--grid", "lookback=[10,20]", "ema_span=[30,50]", "top_pct=0.2")
        assert laptop(grids)["data"]["combinations"] == 4
        params = laptop(_twice(SETUP, "--param", "lookback=10", "ema_span=30"))
        assert params["ok"] is True, params
        # any other option given twice is refused as before
        for argv in (
            _twice(SETUP, "--symbol", "AAA", "BBB"),
            _twice(SETUP, "--profile", "binance_spot", "binance_spot"),
            _twice(SETUP, "--dataset", "other"),
            _twice(OPTIMIZE, "--objective", "sharpe_ratio", "sharpe_ratio"),
        ):
            refused = laptop(argv, 403)["error"]
            assert (refused["kind"], refused["details"]["reason"]) == (
                "FORBIDDEN_COMMAND",
                "repeated",
            )


@pytest.mark.parametrize("place", [0, 1, 2])
def test_no_place_of_a_repeated_option_reads_a_file_of_the_main(
    main_with_worker: Path, place: int
) -> None:
    held = main_with_worker / "kept.json"
    held.write_text('{"lookback": 4242424}', encoding="utf-8")
    with _seat(main_with_worker, "operator", "desktop") as laptop:
        for argv, option in ((SETUP, "--param"), (OPTIMIZE, "--grid")):
            values = ["lookback=10", "ema_span=30", "top_pct=0.2"]
            if argv is SETUP:
                values[2] = "rsi_max=60"
            values[place] = f"@{held}"
            answer = laptop(_twice(argv, option, *values))
            assert (answer["ok"], answer["error"]["code"]) == (False, "CONFIG_ERROR"), answer
            assert "4242424" not in json.dumps(answer)
            values[place] = "-x=1"
            refused = laptop(_twice(argv, option, *values), 403)["error"]
            assert refused["details"]["reason"] == "value"


def test_a_phone_and_an_agent_still_may_not_repeat_an_option(main_with_worker: Path) -> None:
    with _seat(main_with_worker, "mobile", "ios") as phone:
        refused = phone(["runs", "list", "--page", "1", "--page", "2"], 403)["error"]
        assert refused["details"] == {
            "command": "runs list",
            "reason": "repeated",
            "option": "--page",
        }
        for argv in (
            _twice(SETUP, "--param", "a=1", "b=2"),
            _twice(OPTIMIZE, "--grid", "a=1", "b=2"),
        ):
            assert phone(argv, 403)["error"]["details"]["reason"] == "command"
    bot = SimpleNamespace(id="analyst", platform_access="read")
    with pytest.raises(BotForbidden) as agent:
        check_bot(["runs", "list", "--page", "1", "--page", "2"], bot)
    assert agent.value.details["reason"] == "repeated"


def test_an_agent_gains_nothing_from_the_laptops_rights() -> None:
    from vector_trading.services.bots import scopes

    # The agents' own tables decide: `metrics list` was theirs, `data list` stays without `--all`.
    assert dict(scopes.PLATFORM_READ["data list"].options) == {}
    assert "jobs places" not in scopes.PLATFORM_READ and "alphas setup" not in scopes.PLATFORM_READ
    assert (
        "jobs places" not in scopes.REMOTE_ALLOWED and "alphas setup" not in scopes.REMOTE_ALLOWED
    )
    bot = SimpleNamespace(id="analyst", platform_access="read")
    for argv in RUN_ON[:3]:
        with pytest.raises(BotForbidden):
            check_bot(argv, bot)
    assert check_bot(["metrics", "list"], bot) == "metrics list"
