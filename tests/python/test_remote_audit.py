"""Tests for audit.py: JSON lines format and privacy invariants."""

import json
from pathlib import Path

from vector_trading.services.remote.audit import AuditLogger


def test_audit_log_format_and_append(tmp_path: Path) -> None:
    log_file = tmp_path / "remote" / "audit.log"
    logger = AuditLogger(log_file)

    logger.log(
        device_id="d_testdevice",
        command_path="runs list",
        ok=True,
        duration_ms=45,
        client_address="192.168.1.10",
    )
    logger.log(
        device_id="d_testdevice",
        command_path="version",
        ok=True,
        duration_ms=12,
        client_address="192.168.1.10",
    )

    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2

    e1 = json.loads(lines[0])
    assert e1["device_id"] == "d_testdevice"
    assert e1["command_path"] == "runs list"
    assert e1["ok"] is True
    assert e1["duration_ms"] == 45
    assert e1["client_address"] == "192.168.1.10"
    assert "T" in e1["time"] and e1["time"].endswith("Z")

    e2 = json.loads(lines[1])
    assert e2["command_path"] == "version"


def test_audit_never_contains_message_text_or_chat_send_arguments(tmp_path: Path) -> None:
    log_file = tmp_path / "remote" / "audit.log"
    logger = AuditLogger(log_file)

    # In remote mode, chat send audit logs ONLY the command path 'chat send', NEVER the text or arguments
    prompt_payload = "super-secret-user-prompt-12345"
    logger.log(
        device_id="d_phone1",
        command_path="chat send",
        ok=True,
        duration_ms=120,
        client_address="10.0.0.5",
    )

    content = log_file.read_text(encoding="utf-8")
    assert prompt_payload not in content
    entry = json.loads(content.strip())
    assert entry["command_path"] == "chat send"
    # Verify no unexpected fields were written
    assert set(entry.keys()) == {
        "time",
        "device_id",
        "command_path",
        "ok",
        "duration_ms",
        "client_address",
    }
