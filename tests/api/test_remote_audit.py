"""Tests for remote mode audit logging, schema, redaction, and rotation (Spec 30 §3.10, §3.11, §8.1)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots.store import BotStore
from vector_trading.services.remote.audit import AuditLog
from vector_trading.services.settings import load_settings


def test_audit_log_fields_and_redaction(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(settings, remote=cfg)

    audit_path = tmp_path / "remote" / "audit.log"

    with TestClient(app) as client:
        st: RemoteState = app.state.remote

        # 1. GET /healthz should NOT be logged (Spec 30 §3.10)
        client.get("/healthz")
        assert not audit_path.is_file() or audit_path.read_text(encoding="utf-8").strip() == ""

        # 2. POST /pair
        pcode = st.store.create_code(ttl_seconds=300)
        pair_resp = client.post(
            "/api/v1/remote/pair",
            json={"code": pcode.code, "device_name": "Alex's Phone", "platform": "ios"},
        )
        assert pair_resp.status_code == 200
        pair_data = pair_resp.json()
        token = pair_data["token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 3. GET /me
        client.get("/api/v1/remote/me", headers=headers)

        # 4. POST /cli with allowed command and arguments
        client.post(
            "/api/v1/cli",
            headers=headers,
            json={"argv": ["runs", "list", "--page-size", "10"]},
        )

        # 5. POST /cli with forbidden command
        client.post(
            "/api/v1/cli",
            headers=headers,
            json={"argv": ["runs", "delete", "r_super_secret_run"]},
        )

        # 6. Failed 401 request
        client.get("/api/v1/remote/me", headers={"Authorization": "Bearer bad-token-12345"})

    assert audit_path.is_file()
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) >= 5

    parsed_entries = [json.loads(line) for line in lines]
    raw_content = audit_path.read_text(encoding="utf-8")

    # Security verification (Spec 30 §3.11):
    # NEVER in audit log: token, clear code, chat text, argv values after command path
    assert token not in raw_content
    assert pcode.code not in raw_content
    assert "r_super_secret_run" not in raw_content

    # Validate schema of each entry
    required_keys = {
        "ts",
        "device_id",
        "route",
        "command",
        "status",
        "ok",
        "code",
        "reason",
        "duration_ms",
        "client",
    }
    for entry in parsed_entries:
        assert set(entry.keys()) == required_keys
        assert isinstance(entry["ts"], str)
        assert entry["route"] in (
            "pair",
            "me",
            "unpair",
            "commands",
            "cli",
            "stream",
            "cancel",
            "other",
        )
        assert isinstance(entry["status"], int)
        assert isinstance(entry["ok"], bool)
        assert isinstance(entry["duration_ms"], int)
        assert isinstance(entry["client"], str)


def test_audit_log_rotation_at_5_mib(tmp_path: Path) -> None:
    """When the audit file reaches 5 MiB it rotates to audit.log.1 (Spec 30 §3.10)."""
    audit_file = tmp_path / "remote" / "audit.log"
    logger = AuditLog(audit_file)

    # Write data to approach 5 MiB
    dummy_client = "A" * 1024
    for _ in range(10):  # ~5000 lines -> ~5 MiB
        for _ in range(500):
            logger.write(
                device_id="d_test",
                route="cli",
                command="runs list",
                status=200,
                ok=True,
                code=None,
                reason=None,
                duration_ms=5,
                client=dummy_client,
            )

    # Next write triggers rotation
    logger.write(
        device_id="d_test",
        route="cli",
        command="runs list",
        status=200,
        ok=True,
        code=None,
        reason=None,
        duration_ms=1,
        client="127.0.0.1",
    )

    rotated_file = tmp_path / "remote" / "audit.log.1"
    assert rotated_file.is_file()
    assert audit_file.is_file()
    assert audit_file.stat().st_size < 5 * 1024 * 1024


def _paired(client: TestClient, st: RemoteState) -> dict[str, str]:
    pcode = st.store.create_code(ttl_seconds=300)
    resp = client.post(
        "/api/v1/remote/pair",
        json={"code": pcode.code, "device_name": "Phone", "platform": "ios"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_an_unresolved_command_is_audited_as_null(tmp_path: Path) -> None:
    """An argv that names no command logs ``"command": null`` on both gateway routes, and none of
    its words reach the log; a refused registered command keeps its path (Spec 30 section 3.10)."""
    typed = "r_typed_value_7c1"
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="ws", host="127.0.0.1", port=8765))
    audit_path = tmp_path / "remote" / "audit.log"

    with TestClient(app) as client:
        headers = _paired(client, app.state.remote)
        unknown = [[typed], [typed, "list", "--json"], ["nope", typed, "x"]]
        for argv in unknown:
            for route in ("/api/v1/cli", "/api/v1/cli/stream"):
                resp = client.post(route, headers=headers, json={"argv": argv})
                assert resp.status_code == 403, resp.text
                error = resp.json()["error"]
                assert error["kind"] == "FORBIDDEN_COMMAND"
                assert error["details"] == {"command": "", "reason": "command"}
                assert typed not in resp.text
        refused = client.post(
            "/api/v1/cli", headers=headers, json={"argv": ["runs", "delete", typed]}
        )
        assert refused.status_code == 403

    raw = audit_path.read_text(encoding="utf-8")
    assert typed not in raw
    assert "nope" not in raw
    entries = [json.loads(line) for line in raw.splitlines()]
    forbidden = [e for e in entries if e["code"] == "FORBIDDEN_COMMAND"]
    assert [e["command"] for e in forbidden] == [None] * 6 + ["runs delete"]
    assert {e["route"] for e in forbidden} == {"cli", "stream"}
    assert all(e["reason"] == "command" for e in forbidden)


def test_each_change_of_an_agent_leaves_a_line_in_both_logs(tmp_path: Path) -> None:
    """PHR-R8: the remote log names the device and the command, the bots' log the target and the
    origin, and neither a typed word."""
    store = BotStore(tmp_path, lambda: datetime.now(UTC))
    store.create("scout", name="Scout")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    changes = (
        ["bots", "create", "--name", "Secretname"],
        ["bots", "edit", "--name", "Secretname", "--description", "Secretname", "--", "scout"],
        ["bots", "disable", "--", "scout"],
        ["bots", "enable", "--", "scout"],
        ["bots", "avatar", "--style", "2", "--", "scout"],
        ["bots", "schedules", "pause", "--all"],
        ["bots", "schedules", "resume", "--all"],
        ["bots", "delete", "--", "scout"],
    )
    before = len(store.audit.read(limit=100))
    with TestClient(app) as client:
        headers = _paired(client, app.state.remote)
        for argv in changes:
            answer = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
            assert answer.json()["ok"] is True, answer.text

    text = (tmp_path / "remote" / "audit.log").read_text(encoding="utf-8")
    remote = [line for line in map(json.loads, text.splitlines()) if line["route"] == "cli"]
    commands = [argv_path(argv) for argv in changes]
    assert [line["command"] for line in remote] == commands
    assert all(line["device_id"].startswith("d_") for line in remote)
    assert "Secretname" not in text

    entries = store.audit.read(limit=100)[: -before or None]
    bots = [line for line in entries if line["kind"] == "mutation" and line["origin"] == "remote"]
    assert sorted(line["command"] for line in bots) == sorted(commands)
    targets = {line["command"]: line["target"] for line in bots}
    assert targets["bots edit"] == targets["bots delete"] == targets["bots avatar"] == "scout"
    assert "Secretname" not in json.dumps(entries)


def argv_path(argv: list[str]) -> str:
    return " ".join(argv[: 3 if argv[1] == "schedules" else 2])


def test_the_text_typed_on_the_phone_is_in_no_log(tmp_path: Path) -> None:
    """PHR-R15: one line in each log for a soul and a schedule, on both routes; a task with a
    secret is refused."""
    store = BotStore(tmp_path, lambda: datetime.now(UTC))
    store.create("scout", name="Scout")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    soul = ["bots", "soul", "set", "--", "scout", "-"]
    task = ["bots", "schedules", "add", "--name", "Morning", "--every", "1h", "--", "scout", "-"]
    before = len(store.audit.read(limit=100))
    with TestClient(app) as client:
        headers = _paired(client, app.state.remote)

        def call(route: str, argv: list[str], text: str, request_id: str) -> dict[str, object]:
            body = {"argv": argv, "stdin": text, "request_id": request_id}
            answer = client.post(route, headers=headers, json=body)
            assert answer.status_code == 200, answer.text
            last: dict[str, object] = json.loads(answer.text.splitlines()[-1])
            return last

        for route, argv in (("/api/v1/cli", soul), ("/api/v1/cli/stream", task)):
            assert (
                call(route, argv, "Privateword for you.\n", f"tap-{len(argv)}-0001")["ok"] is True
            )
        refused = call("/api/v1/cli", task, "api_key = abcdefgh12345678\n", "tap-0003")
    error = refused["error"]
    assert isinstance(error, dict)
    assert (error["code"], error["details"]["reason"]) == ("SCHEDULE_INVALID", "secret")

    text = (tmp_path / "remote" / "audit.log").read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert [line["command"] for line in lines if line["route"] in ("cli", "stream")] == [
        "bots soul set", "bots schedules add", "bots schedules add",
    ]  # fmt: skip
    entries = store.audit.read(limit=100)[: -before or None]
    assert len([line for line in entries if line["kind"] == "mutation"]) == 2
    held = [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and b"Privateword" in path.read_bytes()
    ]
    names = sorted(path.relative_to(tmp_path).as_posix() for path in held)
    # Only the soul itself and the schedule's own file.
    assert names == ["bots/.schedules/bots/scout.json", "bots/scout/SOUL.md"]
