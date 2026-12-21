"""The kept result of ``connectors doctor`` (``services/connector_health``, UX11-15)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from vector_trading.services import connector_health as health

T0 = datetime(2026, 12, 19, 9, 30, tzinfo=UTC)
CREATED = "2026-12-01T00:00:00Z"
CHECKS = [
    {"name": "fields", "ok": True, "detail": "every required field is present", "fix": ""},
    {"name": "session", "ok": False, "detail": "never authenticated", "fix": "Run auth."},
    {"name": "halt", "ok": False, "detail": "halted", "fix": "Run resume."},
]


def test_a_run_is_kept_with_its_time_verdict_and_failed_names(tmp_path: Path) -> None:
    kept = health.record(tmp_path, "fake:main", CREATED, T0, CHECKS)
    assert kept == health.Health(at=T0, ok=False, failed=("session", "halt"))
    assert health.read(tmp_path, "fake:main", CREATED) == kept
    assert health.row(kept) == {
        "state": "warning",
        "at": "2026-12-19T09:30:00Z",
        "ok": False,
        "failed": ["session", "halt"],
    }


def test_the_file_keeps_no_detail_or_fix_text(tmp_path: Path) -> None:
    health.record(tmp_path, "fake:main", CREATED, T0, CHECKS)
    path = tmp_path / "fake-main.health.json"
    assert json.loads(path.read_text()) == {
        "key": "fake:main",
        "created_at": CREATED,
        "at": "2026-12-19T09:30:00Z",
        "ok": False,
        "failed": ["session", "halt"],
    }
    assert "never authenticated" not in path.read_text()


def test_a_passing_run_is_ok(tmp_path: Path) -> None:
    kept = health.record(tmp_path, "fake:main", CREATED, T0, CHECKS[:1])
    assert health.row(kept)["state"] == "ok"
    assert health.row(kept)["failed"] == []


def test_the_last_run_wins(tmp_path: Path) -> None:
    health.record(tmp_path, "fake:main", CREATED, T0, CHECKS)
    later = T0.replace(hour=10)
    health.record(tmp_path, "fake:main", CREATED, later, CHECKS[:1])
    assert health.read(tmp_path, "fake:main", CREATED) == health.Health(later, True, ())


def test_never_checked_reads_unchecked(tmp_path: Path) -> None:
    assert health.read(tmp_path, "fake:main", CREATED) is None
    assert health.row(None) == {"state": "unchecked", "at": None, "ok": None, "failed": []}


def test_an_account_added_again_under_the_name_is_unchecked(tmp_path: Path) -> None:
    health.record(tmp_path, "fake:main", CREATED, T0, CHECKS)
    assert health.read(tmp_path, "fake:main", "2026-12-18T00:00:00Z") is None


def test_a_damaged_or_foreign_record_reads_unchecked(tmp_path: Path) -> None:
    path = tmp_path / "fake-main.health.json"
    path.write_text("{not json")
    assert health.read(tmp_path, "fake:main", CREATED) is None
    path.write_text(json.dumps({"key": "fake:main", "created_at": CREATED, "at": "x"}))
    assert health.read(tmp_path, "fake:main", CREATED) is None
    # A record names its own key: a file given another account's name reads as unchecked.
    health.record(tmp_path, "fake:a-b", CREATED, T0, CHECKS)
    health.health_path(tmp_path, "fake:a-b").rename(health.health_path(tmp_path, "fake-a:b"))
    assert health.read(tmp_path, "fake-a:b", CREATED) is None


def test_the_record_is_named_from_the_account_stem(tmp_path: Path) -> None:
    assert health.health_path(tmp_path, "fake:main") == tmp_path / "fake-main.health.json"
    otp = health.health_path(tmp_path, "fake-otp:main")
    other = health.health_path(tmp_path, "fake:otp-main")
    assert (otp.name, other.name) == ("fake%2Dotp-main.health.json", "fake-otp%2Dmain.health.json")


def test_two_accounts_that_once_shared_a_record_name_keep_their_own(tmp_path: Path) -> None:
    first = health.record(tmp_path, "fake-otp:main", CREATED, T0, CHECKS)
    second = health.record(tmp_path, "fake:otp-main", CREATED, T0, CHECKS[:1])
    assert health.read(tmp_path, "fake-otp:main", CREATED) == first
    assert health.read(tmp_path, "fake:otp-main", CREATED) == second
    assert not (tmp_path / "fake-otp-main.health.json").exists()


def test_failed_names_are_bounded(tmp_path: Path) -> None:
    many = [{"name": f"{'n' * 80}{i}", "ok": False} for i in range(80)]
    kept = health.record(tmp_path, "fake:main", CREATED, T0, many)
    assert len(kept.failed) == health.MAX_FAILED
    assert all(len(name) == health.MAX_NAME for name in kept.failed)
