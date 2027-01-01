"""The ``pbt bots schedules`` management commands (Spec 32 sections 10.4 to 10.11 and 10.13).

Every command is exercised in text and ``--json`` form with the field sets of 10.3, the error
codes of 10.14, the bot-actor frequency gate in a real subprocess, and the write-confinement test
of 13.2.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.paths import (
    bots_root,
    lock_path,
    runs_file,
    schedule_file,
    scheduler_file,
)

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

REPO_ROOT = Path(__file__).resolve().parents[2]

INFO_FIELDS = {
    "bot_id",
    "id",
    "name",
    "prompt",
    "trigger",
    "trigger_text",
    "enabled",
    "status",
    "harness",
    "model",
    "reasoning",
    "misfire",
    "catchup_minutes",
    "timeout_minutes",
    "fires_per_day",
    "next_run_at",
    "last_run",
    "recent_runs",
    "created_at",
    "updated_at",
    "created_by",
}
DETAIL_FIELDS = INFO_FIELDS | {"next_runs"}


def ok(out: Out) -> dict[str, Any]:
    """The ``data`` of a successful ``--json`` envelope."""
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    assert isinstance(envelope["data"], dict)
    return envelope["data"]


def error(out: Out) -> dict[str, Any]:
    """The ``error`` object of a failed ``--json`` envelope."""
    assert out.code == 1, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is False
    assert envelope["schema"] == "vt.error.v1"
    return envelope["error"]


def schema(out: Out) -> str:
    """The schema name of a successful ``--json`` envelope."""
    assert out.code == 0, out.stderr + out.stdout
    return str(out.json()["schema"])


def make_bot(pbt: Callable[..., Out], bot_id: str) -> None:
    """Create one bot with the sample defaults."""
    ok(pbt("bots", "create", bot_id, "--json"))


def add_schedule(
    pbt: Callable[..., Out],
    bot_id: str = "analyst",
    schedule_id: str = "daily",
    *options: str,
    prompt: str = "Write the report.",
) -> Out:
    """Add one schedule whose prompt comes from standard input."""
    return pbt(
        "bots", "schedules", "add", bot_id, schedule_id, "-", *options, "--json", input=prompt
    )


def _schedules_file(home: Path, bot_id: str) -> Path:
    return schedule_file(bots_root(home), bot_id)


def _load_schedules(home: Path, bot_id: str) -> dict[str, Any]:
    return json.loads(_schedules_file(home, bot_id).read_text(encoding="utf-8"))


def _save_schedules(home: Path, bot_id: str, payload: dict[str, Any]) -> None:
    _schedules_file(home, bot_id).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _run_line(bot_id: str, schedule_id: str, run_id: str, started_at: str) -> str:
    """One ``running`` run line, as the runner writes it (section 8.6)."""
    return (
        json.dumps(
            {
                "schema": "vt.schedules.run.v1",
                "run_id": run_id,
                "bot_id": bot_id,
                "schedule_id": schedule_id,
                "trigger": "manual",
                "actor": "user",
                "due_at": None,
                "started_at": started_at,
                "finished_at": None,
                "status": "running",
                "reason": None,
                "late_seconds": 0,
                "missed_count": 0,
                "session_id": None,
                "message_id": None,
                "error": None,
                "duration_ms": 0,
            }
        )
        + "\n"
    )


def _run_pbt(
    *args: str,
    home: Path,
    bot_id: str | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``pbt`` in a subprocess with the environment a bot actor sees."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    if bot_id is None:
        env.pop("VT_BOT_ID", None)
    else:
        env["VT_BOT_ID"] = bot_id
    env.pop("VT_BOT_ORIGIN", None)
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


# -- list -----------------------------------------------------------------------------------------


def test_schedules_list_of_an_empty_home(pbt: Callable[..., Out]) -> None:
    out = pbt("bots", "schedules", "list", "--json")

    assert schema(out) == "vt.bots.schedules.list.v1"
    data = ok(out)
    assert set(data) == {"items", "total", "scheduler"}
    assert data["items"] == []
    assert data["total"] == 0
    assert data["scheduler"] == {"enabled": True, "running": False}


def test_schedules_list_json_has_the_info_fields(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    data = ok(pbt("bots", "schedules", "list", "--json"))

    assert data["total"] == 1
    item = data["items"][0]
    assert set(item) == INFO_FIELDS
    assert item["bot_id"] == "analyst"
    assert item["id"] == "daily"
    assert item["name"] == "Daily"
    assert item["prompt"] == "Write the report."
    assert item["trigger"]["kind"] == "interval"
    assert item["trigger"]["minutes"] == 120
    assert item["trigger_text"] == "Every 2 hours"
    assert item["enabled"] is True and item["status"] == "active"
    assert item["harness"] is None and item["model"] is None and item["reasoning"] is None
    assert item["misfire"] == "run-once"
    assert item["catchup_minutes"] == 360 and item["timeout_minutes"] == 30
    assert item["fires_per_day"] == 12
    assert re.match(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", item["next_run_at"])
    assert item["last_run"] is None
    assert item["created_by"] == "user"
    assert data["scheduler"] == {"enabled": True, "running": False}


def test_schedules_list_text_has_the_columns_and_the_warning(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--cron", "0 9 * * 1-5", "--tz", "Asia/Ho_Chi_Minh"))

    out = pbt("bots", "schedules", "list")

    assert out.code == 0
    for header in (
        "Bot",
        "Schedule",
        "Name",
        "Trigger",
        "Status",
        "Next run (UTC)",
        "Last run",
    ):
        assert header in out.stdout
    assert "analyst" in out.stdout and "daily" in out.stdout
    assert "Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)" in out.stdout
    assert "No scheduler is running; schedules fire only while" in out.stdout


def test_schedules_list_orders_and_filters(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")
    pbt("bots", "move", "analyst", "--department", "research", "--json")
    make_bot(pbt, "scout")
    pbt("bots", "move", "scout", "--department", "research", "--json")
    make_bot(pbt, "helper")
    ok(add_schedule(pbt, "father", "chief-report", "--every", "2h"))
    ok(add_schedule(pbt, "analyst", "zeta", "--every", "2h"))
    ok(add_schedule(pbt, "analyst", "alpha", "--every", "2h"))
    ok(add_schedule(pbt, "scout", "scan", "--every", "2h"))
    ok(add_schedule(pbt, "helper", "misc", "--every", "2h"))
    pbt("bots", "schedules", "pause", "analyst", "zeta", "--json")

    ordered = ok(pbt("bots", "schedules", "list", "--json"))
    assert [(item["bot_id"], item["id"]) for item in ordered["items"]] == [
        ("father", "chief-report"),
        ("analyst", "alpha"),
        ("analyst", "zeta"),
        ("scout", "scan"),
        ("helper", "misc"),
    ]

    research = ok(pbt("bots", "schedules", "list", "--department", "research", "--json"))
    assert [(item["bot_id"], item["id"]) for item in research["items"]] == [
        ("analyst", "alpha"),
        ("analyst", "zeta"),
        ("scout", "scan"),
    ]

    one_bot = ok(pbt("bots", "schedules", "list", "analyst", "--json"))
    assert [item["id"] for item in one_bot["items"]] == ["alpha", "zeta"]

    paused = ok(pbt("bots", "schedules", "list", "--status", "paused", "--json"))
    assert [(item["bot_id"], item["id"]) for item in paused["items"]] == [("analyst", "zeta")]


def test_schedules_list_errors(pbt: Callable[..., Out]) -> None:
    pbt("departments", "create", "research", "--json")
    make_bot(pbt, "analyst")

    combined = error(
        pbt(
            "bots",
            "schedules",
            "list",
            "analyst",
            "--department",
            "research",
            "--json",
        )
    )
    assert combined["code"] == "SCHEDULE_INVALID"
    assert combined["details"]["reason"] == "options"

    unknown_bot = error(pbt("bots", "schedules", "list", "nobody", "--json"))
    assert unknown_bot["code"] == "BOT_NOT_FOUND"

    unknown_department = error(pbt("bots", "schedules", "list", "--department", "nope", "--json"))
    assert unknown_department["code"] == "DEPARTMENT_NOT_FOUND"

    bad_status = error(pbt("bots", "schedules", "list", "--status", "sleeping", "--json"))
    assert bad_status["code"] == "SCHEDULE_INVALID"
    assert bad_status["details"]["reason"] == "status"


# -- show -----------------------------------------------------------------------------------------


def test_schedules_show_json_and_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(
        add_schedule(
            pbt,
            "analyst",
            "daily",
            "--cron",
            "0 9 * * 1-5",
            "--tz",
            "Asia/Ho_Chi_Minh",
            "--name",
            "Morning report",
            prompt="Write the morning report.",
        )
    )

    shown = pbt("bots", "schedules", "show", "analyst", "daily", "--json")
    assert schema(shown) == "vt.bots.schedules.show.v1"
    detail = ok(shown)
    assert set(detail) == DETAIL_FIELDS
    assert detail["name"] == "Morning report"
    assert detail["prompt"] == "Write the morning report."
    assert detail["next_runs"] and len(detail["next_runs"]) == 5
    for moment in detail["next_runs"]:
        assert re.match(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", moment)

    text = pbt("bots", "schedules", "show", "analyst", "daily")
    assert text.code == 0
    lines = text.stdout.splitlines()
    for label in (
        "bot",
        "id",
        "name",
        "trigger",
        "status",
        "harness",
        "model",
        "misfire",
        "catchup",
        "timeout",
        "next run",
        "last run",
        "created by",
    ):
        assert any(line.startswith(label) for line in lines), label
    assert not any(line.startswith("session") for line in lines)
    assert "Next runs:" in lines
    assert lines.count("Next runs:") == 1
    assert "Asia/Ho_Chi_Minh" in text.stdout
    assert text.stdout.rstrip().endswith("Write the morning report.")


def test_schedules_show_unknown_schedule(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    missing = error(pbt("bots", "schedules", "show", "analyst", "nope", "--json"))

    assert missing["code"] == "SCHEDULE_NOT_FOUND"
    assert missing["message"] == "schedule 'nope' of bot 'analyst' not found"


# -- add ------------------------------------------------------------------------------------------


def test_schedules_add_json_and_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(
        pbt(
            "bots",
            "files",
            "write",
            "analyst",
            "prompts/brief.md",
            "-",
            "--json",
            input="# Brief\nDo it.\n",
        )
    )

    added = pbt(
        "bots",
        "schedules",
        "add",
        "analyst",
        "daily",
        "--prompt-file",
        "prompts/brief.md",
        "--every",
        "2h",
        "--misfire",
        "skip",
        "--catchup",
        "12h",
        "--timeout",
        "10m",
        "--harness",
        "claude",
        "--model",
        "sonnet",
        "--json",
    )
    assert schema(added) == "vt.bots.schedules.add.v1"
    detail = ok(added)
    assert set(detail) == DETAIL_FIELDS | {"saved"}
    assert detail["saved"] is True
    assert detail["prompt"] == "# Brief\nDo it."
    assert detail["harness"] == "claude" and detail["model"] == "sonnet"
    assert detail["misfire"] == "skip"
    assert detail["catchup_minutes"] == 720 and detail["timeout_minutes"] == 10
    assert detail["next_run_at"] is not None

    text = pbt(
        "bots",
        "schedules",
        "add",
        "analyst",
        "second",
        "-",
        "--every",
        "2h",
        input="Another prompt.",
    )
    assert text.code == 0
    assert text.stdout.startswith("Added schedule second to analyst; next run ")
    assert text.stdout.rstrip().endswith("(UTC)")


def test_schedules_add_paused_and_dry_run(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    paused = ok(add_schedule(pbt, "analyst", "later", "--every", "2h", "--paused"))
    assert paused["saved"] is True
    assert paused["enabled"] is False and paused["status"] == "paused"
    assert paused["next_run_at"] is None

    text = pbt(
        "bots",
        "schedules",
        "add",
        "analyst",
        "stopped",
        "-",
        "--every",
        "2h",
        "--paused",
        input="x",
    )
    assert text.stdout.strip() == "Added schedule stopped to analyst (paused)"

    dry = ok(add_schedule(pbt, "analyst", "preview", "--cron", "0 9 * * 1-5", "--dry-run"))
    assert dry["saved"] is False and dry["id"] == "preview"
    assert _schedules_stems(pbt) == {"later", "stopped"}

    dry_text = pbt(
        "bots",
        "schedules",
        "add",
        "analyst",
        "again",
        "-",
        "--every",
        "2h",
        "--dry-run",
        input="x",
    )
    assert dry_text.stdout.startswith("Dry run: schedule again of analyst would run at:\n")
    assert "again" not in _schedules_stems(pbt)


def _schedules_stems(pbt: Callable[..., Out]) -> set[str]:
    data = ok(pbt("bots", "schedules", "list", "--json"))
    return {item["id"] for item in data["items"]}


def test_schedules_add_prompt_rules(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    none = error(pbt("bots", "schedules", "add", "analyst", "daily", "--every", "2h", "--json"))
    assert none["code"] == "SCHEDULE_INVALID"
    assert none["details"]["reason"] == "prompt"

    both = error(
        pbt(
            "bots",
            "schedules",
            "add",
            "analyst",
            "daily",
            "-",
            "--prompt-file",
            "x.md",
            "--every",
            "2h",
            "--json",
            input="x",
        )
    )
    assert both["details"]["reason"] == "prompt"

    secret = error(add_schedule(pbt, "analyst", "daily", "--every", "2h", prompt="api_key=abc"))
    assert secret["code"] == "SCHEDULE_INVALID"
    assert secret["details"]["reason"] == "secret"

    # The prompt file is read below the target bot's files/ and confined.
    ok(
        pbt(
            "bots",
            "files",
            "write",
            "analyst",
            "prompt.md",
            "-",
            "--json",
            input="From a file.\n",
        )
    )
    from_file = ok(
        pbt(
            "bots",
            "schedules",
            "add",
            "analyst",
            "daily",
            "--prompt-file",
            "prompt.md",
            "--every",
            "2h",
            "--json",
        )
    )
    assert from_file["prompt"] == "From a file."


def test_schedules_add_trigger_and_option_errors(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    interval = error(add_schedule(pbt, "analyst", "daily", "--every", "1m"))
    assert interval["code"] == "SCHEDULE_INVALID"
    assert interval["details"]["reason"] == "interval"

    past = error(add_schedule(pbt, "analyst", "daily", "--at", "2020-01-01 09:00"))
    assert past["details"]["reason"] == "past"

    harness = error(add_schedule(pbt, "analyst", "daily", "--every", "2h", "--harness", "nope"))
    assert harness["details"]["reason"] == "harness"

    none = error(add_schedule(pbt, "analyst", "daily"))
    assert none["details"]["reason"] == "trigger"

    tz = error(add_schedule(pbt, "analyst", "daily", "--every", "2h", "--tz", "UTC"))
    assert tz["details"]["reason"] == "options"

    unknown_bot = error(add_schedule(pbt, "nobody", "daily", "--every", "2h"))
    assert unknown_bot["code"] == "BOT_NOT_FOUND"


def test_schedules_add_duplicate(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    duplicate = error(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    assert duplicate["code"] == "SCHEDULE_EXISTS"
    assert duplicate["message"] == "schedule 'daily' of bot 'analyst' already exists"


# -- edit -----------------------------------------------------------------------------------------


def test_schedules_edit_json_and_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(
        add_schedule(
            pbt,
            "analyst",
            "daily",
            "--every",
            "2h",
            "--harness",
            "claude",
            "--model",
            "sonnet",
        )
    )

    edited = pbt(
        "bots",
        "schedules",
        "edit",
        "analyst",
        "daily",
        "--name",
        "Daily report",
        "--cron",
        "0 9 * * 1-5",
        "--tz",
        "Asia/Ho_Chi_Minh",
        "--clear-model",
        "--json",
    )
    assert schema(edited) == "vt.bots.schedules.edit.v1"
    detail = ok(edited)
    assert set(detail) == DETAIL_FIELDS | {"saved"}
    assert detail["saved"] is True
    assert detail["name"] == "Daily report"
    assert detail["model"] is None and detail["harness"] == "claude"
    assert detail["trigger"] == {
        "kind": "cron",
        "cron": "0 9 * * 1-5",
        "timezone": "Asia/Ho_Chi_Minh",
    }

    text = pbt("bots", "schedules", "edit", "analyst", "daily", "--name", "Morning")
    assert text.code == 0
    assert text.stdout.strip() == "Saved schedule daily of analyst"

    prompt = ok(
        pbt(
            "bots",
            "schedules",
            "edit",
            "analyst",
            "daily",
            "-",
            "--json",
            input="New prompt.\n",
        )
    )
    assert prompt["prompt"] == "New prompt."

    dry = ok(
        pbt(
            "bots",
            "schedules",
            "edit",
            "analyst",
            "daily",
            "--every",
            "6h",
            "--dry-run",
            "--json",
        )
    )
    assert dry["saved"] is False
    assert dry["trigger"]["minutes"] == 360
    assert ok(pbt("bots", "schedules", "show", "analyst", "daily", "--json"))["trigger"] == {
        "kind": "cron",
        "cron": "0 9 * * 1-5",
        "timezone": "Asia/Ho_Chi_Minh",
    }


def test_schedules_edit_errors(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    nothing = error(pbt("bots", "schedules", "edit", "analyst", "daily", "--json"))
    assert nothing["code"] == "SCHEDULE_INVALID"
    assert nothing["details"]["reason"] == "nothing"

    options = error(
        pbt(
            "bots",
            "schedules",
            "edit",
            "analyst",
            "daily",
            "--harness",
            "claude",
            "--clear-harness",
            "--json",
        )
    )
    assert options["details"]["reason"] == "options"

    missing = error(pbt("bots", "schedules", "edit", "analyst", "nope", "--name", "X", "--json"))
    assert missing["code"] == "SCHEDULE_NOT_FOUND"


@pytest.mark.parametrize(
    "argv",
    [
        ["add", "analyst", "second", "--every", "2h", "--session", "reuse", "-"],
        ["add", "analyst", "second", "--every", "2h", "--session", "new", "-"],
        ["edit", "analyst", "daily", "--session", "new"],
    ],
)
def test_schedules_session_option_is_a_usage_error(
    pbt: Callable[..., Out], home: Path, argv: list[str]
) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))
    before = _schedules_file(home, "analyst").read_bytes()

    out = pbt("bots", "schedules", *argv, "--json", input="Another prompt.")

    assert out.code == 2, out.stderr + out.stdout
    assert "--session" in out.stderr + out.stdout
    assert _schedules_file(home, "analyst").read_bytes() == before


def test_schedules_old_file_is_shown_and_written_back_without_session(
    pbt: Callable[..., Out], home: Path
) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))
    payload = _load_schedules(home, "analyst")
    payload["schedules"][0]["session"] = "reuse"
    payload["schedules"][0]["state"]["session_id"] = "s_1234abcd"
    _save_schedules(home, "analyst", payload)

    shown = ok(pbt("bots", "schedules", "show", "analyst", "daily", "--json"))
    assert set(shown) == DETAIL_FIELDS
    edited = ok(pbt("bots", "schedules", "edit", "analyst", "daily", "--model", "sonnet", "--json"))
    assert set(edited) == DETAIL_FIELDS | {"saved"}

    [stored] = _load_schedules(home, "analyst")["schedules"]
    assert "session" not in stored
    assert "session_id" not in stored["state"]


# -- pause and resume -----------------------------------------------------------------------------


def test_schedules_pause_and_resume_one(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    paused = pbt("bots", "schedules", "pause", "analyst", "daily", "--json")
    assert schema(paused) == "vt.bots.schedules.state.v1"
    data = ok(paused)
    assert set(data) == {"scope", "schedule", "scheduler_enabled"}
    assert data["scope"] == "one" and data["scheduler_enabled"] is True
    assert data["schedule"]["status"] == "paused"
    assert data["schedule"]["next_run_at"] is None

    text = pbt("bots", "schedules", "pause", "analyst", "daily")
    assert text.stdout.strip() == "Paused schedule daily of analyst"

    resumed = pbt("bots", "schedules", "resume", "analyst", "daily", "--json")
    data = ok(resumed)
    assert data["scope"] == "one"
    assert data["schedule"]["status"] == "active"
    assert data["schedule"]["next_run_at"] is not None

    text = pbt("bots", "schedules", "resume", "analyst", "daily")
    assert text.stdout.startswith("Resumed schedule daily of analyst; next run ")
    assert text.stdout.rstrip().endswith("(UTC)")


def test_schedules_pause_and_resume_all(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    paused = ok(pbt("bots", "schedules", "pause", "--all", "--json"))
    assert paused == {"scope": "all", "schedule": None, "scheduler_enabled": False}
    assert pbt("bots", "schedules", "pause", "--all").stdout.strip() == "Paused all schedules"

    listing = ok(pbt("bots", "schedules", "list", "--json"))
    assert listing["scheduler"]["enabled"] is False
    assert listing["items"][0]["status"] == "scheduler-paused"

    resumed = ok(pbt("bots", "schedules", "resume", "--all", "--json"))
    assert resumed == {"scope": "all", "schedule": None, "scheduler_enabled": True}
    assert pbt("bots", "schedules", "resume", "--all").stdout.strip() == "Resumed all schedules"


def test_schedules_pause_and_resume_option_errors(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    with_positionals = error(
        pbt("bots", "schedules", "pause", "analyst", "daily", "--all", "--json")
    )
    assert with_positionals["code"] == "SCHEDULE_INVALID"
    assert with_positionals["details"]["reason"] == "options"

    missing = error(pbt("bots", "schedules", "resume", "--json"))
    assert missing["details"]["reason"] == "options"


def test_schedules_resume_past_and_done_once(pbt: Callable[..., Out], home: Path) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "soon", "--at", "2030-01-01 09:00", "--paused"))
    ok(add_schedule(pbt, "analyst", "done", "--at", "2030-01-02 09:00", "--paused"))

    payload = _load_schedules(home, "analyst")
    payload["schedules"][0]["trigger"] = {
        "kind": "once",
        "at": "2020-01-01T00:00:00Z",
        "timezone": "UTC",
    }
    payload["schedules"][1]["state"]["done"] = True
    _save_schedules(home, "analyst", payload)

    past = error(pbt("bots", "schedules", "resume", "analyst", "soon", "--json"))
    assert past["code"] == "SCHEDULE_INVALID"
    assert past["details"]["reason"] == "past"
    assert "set a new one with: vth bots schedules edit analyst soon --at" in past["message"]

    done = error(pbt("bots", "schedules", "resume", "analyst", "done", "--json"))
    assert done["details"]["reason"] == "done"


# -- delete ---------------------------------------------------------------------------------------


def test_schedules_delete_json_and_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    removed = pbt("bots", "schedules", "delete", "analyst", "daily", "--json")
    assert schema(removed) == "vt.bots.schedules.delete.v1"
    assert ok(removed) == {"bot_id": "analyst", "id": "daily", "deleted": True}

    assert pbt("bots", "schedules", "list", "--json").json()["data"]["items"] == []

    ok(add_schedule(pbt, "analyst", "second", "--every", "2h"))
    text = pbt("bots", "schedules", "delete", "analyst", "second")
    assert text.stdout.strip() == "Deleted schedule second of analyst"

    missing = error(pbt("bots", "schedules", "delete", "analyst", "nope", "--json"))
    assert missing["code"] == "SCHEDULE_NOT_FOUND"


# -- preview --------------------------------------------------------------------------------------


def test_schedules_preview_json_and_text(pbt: Callable[..., Out]) -> None:
    preview = pbt(
        "bots",
        "schedules",
        "preview",
        "--cron",
        "0 9 * * 1-5",
        "--tz",
        "Asia/Ho_Chi_Minh",
        "--count",
        "3",
        "--json",
    )
    assert schema(preview) == "vt.bots.schedules.preview.v1"
    data = ok(preview)
    assert set(data) == {"trigger", "trigger_text", "fires_per_day", "next_runs"}
    assert data["trigger"] == {
        "kind": "cron",
        "cron": "0 9 * * 1-5",
        "timezone": "Asia/Ho_Chi_Minh",
    }
    assert data["trigger_text"] == "Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)"
    assert data["fires_per_day"] == 1
    assert len(data["next_runs"]) == 3

    text = pbt("bots", "schedules", "preview", "--every", "2h", "--count", "2")
    assert text.code == 0
    lines = text.stdout.splitlines()
    assert lines[0] == "Every 2 hours"
    assert len(lines) == 3
    assert lines[1].endswith("(UTC)")


def test_schedules_preview_errors(pbt: Callable[..., Out]) -> None:
    count = error(pbt("bots", "schedules", "preview", "--every", "2h", "--count", "0", "--json"))
    assert count["code"] == "SCHEDULE_INVALID"
    assert count["details"]["reason"] == "count"

    missing = error(pbt("bots", "schedules", "preview", "--json"))
    assert missing["details"]["reason"] == "trigger"

    many = error(
        pbt("bots", "schedules", "preview", "--every", "2h", "--at", "2030-01-01 09:00", "--json")
    )
    assert many["details"]["reason"] == "trigger"

    tz = error(pbt("bots", "schedules", "preview", "--every", "2h", "--tz", "UTC", "--json"))
    assert tz["details"]["reason"] == "options"

    bad_cron = error(pbt("bots", "schedules", "preview", "--cron", "*/2 * * * *", "--json"))
    assert bad_cron["code"] == "SCHEDULE_INVALID"
    assert bad_cron["details"]["reason"] == "cron-frequency"


# -- status ---------------------------------------------------------------------------------------


def test_schedules_status_json_and_text(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))
    ok(add_schedule(pbt, "analyst", "later", "--every", "2h", "--paused"))

    status = pbt("bots", "schedules", "status", "--json")
    assert schema(status) == "vt.bots.schedules.status.v1"
    data = ok(status)
    assert set(data) == {
        "enabled",
        "running",
        "holder",
        "max_concurrent_runs",
        "default_timezone",
        "active_runs",
        "counts",
    }
    assert data["enabled"] is True and data["running"] is False and data["holder"] is None
    assert data["max_concurrent_runs"] == 2 and data["default_timezone"] == "UTC"
    assert data["active_runs"] == []
    assert data["counts"] == {"schedules": 2, "active": 1, "paused": 1, "done": 0}

    text = pbt("bots", "schedules", "status")
    assert text.code == 0
    assert "enabled" in text.stdout and "schedules" in text.stdout


def test_schedules_status_holder_and_active_runs(pbt: Callable[..., Out], home: Path) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "scan", "--every", "2h"))
    root = bots_root(home)

    scheduler_lock = FileLock(lock_path(root, "scheduler"))
    assert scheduler_lock.try_acquire()
    scheduler_file(root).parent.mkdir(parents=True, exist_ok=True)
    scheduler_file(root).write_text(
        json.dumps(
            {
                "schema": "vt.scheduler.v1",
                "pid": 4321,
                "host": "serve",
                "started_at": "2026-11-22T05:00:00Z",
                "heartbeat_at": "2026-11-22T05:10:30Z",
                "version": "0.4.0",
            }
        ),
        encoding="utf-8",
    )
    run_lock = FileLock(lock_path(root, "run-analyst"))
    assert run_lock.try_acquire()
    runs_file(root, "analyst").parent.mkdir(parents=True, exist_ok=True)
    runs_file(root, "analyst").write_text(
        _run_line(
            "analyst",
            "scan",
            "scan.20261122T060002Z",
            "2026-11-22T06:00:02Z",
        ),
        encoding="utf-8",
    )
    try:
        data = ok(pbt("bots", "schedules", "status", "--json"))
        listing = ok(pbt("bots", "schedules", "list", "--json"))
    finally:
        run_lock.release()
        scheduler_lock.release()

    assert listing["scheduler"] == {"enabled": True, "running": True}
    assert data["running"] is True
    assert data["holder"] == {
        "pid": 4321,
        "host": "serve",
        "started_at": "2026-11-22T05:00:00Z",
        "heartbeat_at": "2026-11-22T05:10:30Z",
        "version": "0.4.0",
    }
    assert data["active_runs"] == [
        {
            "bot_id": "analyst",
            "schedule_id": "scan",
            "run_id": "scan.20261122T060002Z",
            "started_at": "2026-11-22T06:00:02Z",
        }
    ]


# -- config ---------------------------------------------------------------------------------------


def test_schedules_config_json_and_text(pbt: Callable[..., Out]) -> None:
    shown = pbt("bots", "schedules", "config", "--json")
    assert schema(shown) == "vt.bots.schedules.config.v1"
    data = ok(shown)
    assert data["schema"] == "vt.schedules.settings.v1"
    assert data["enabled"] is True
    assert data["max_concurrent_runs"] == 2
    assert data["default_timezone"] == "UTC"
    assert data["updated_at"] is None

    changed = ok(
        pbt(
            "bots",
            "schedules",
            "config",
            "--max-concurrent",
            "3",
            "--timezone",
            "Asia/Ho_Chi_Minh",
            "--json",
        )
    )
    assert changed["max_concurrent_runs"] == 3
    assert changed["default_timezone"] == "Asia/Ho_Chi_Minh"
    assert changed["updated_at"] is not None

    text = pbt("bots", "schedules", "config")
    assert text.code == 0
    assert "max concurrent runs" in text.stdout and "Asia/Ho_Chi_Minh" in text.stdout


def test_schedules_config_errors(pbt: Callable[..., Out]) -> None:
    limit = error(pbt("bots", "schedules", "config", "--max-concurrent", "5", "--json"))
    assert limit["code"] == "SCHEDULE_INVALID"
    assert limit["details"]["reason"] == "limit"

    text_limit = error(pbt("bots", "schedules", "config", "--max-concurrent", "x", "--json"))
    assert text_limit["details"]["reason"] == "limit"

    zone = error(pbt("bots", "schedules", "config", "--timezone", "Mars/Base", "--json"))
    assert zone["code"] == "SCHEDULE_INVALID"
    assert zone["details"]["reason"] == "timezone"


# -- the bot-actor frequency gate -----------------------------------------------------------------


def test_bot_actor_frequency_gate_needs_the_user(home: Path, pbt: Callable[..., Out]) -> None:
    ok(pbt("bots", "list", "--json"))
    prompt = home / "bots" / "father" / "files" / "prompts" / "scan.md"
    prompt.parent.mkdir(parents=True, exist_ok=True)
    prompt.write_text("Scan the new runs.\n", encoding="utf-8")

    out = _run_pbt(
        "bots",
        "schedules",
        "add",
        "father",
        "scan",
        "--every",
        "5m",
        "--prompt-file",
        "prompts/scan.md",
        "--json",
        home=home,
        bot_id="father",
    )

    assert out.returncode == 1, out.stderr
    payload = json.loads(out.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "BOT_CONFIRM_REQUIRED"
    assert payload["error"]["details"] == {"command": "bots schedules add", "reason": "frequency"}
    assert "fires 288 times a day and needs the user's confirmation" in payload["error"]["message"]
    assert payload["error"]["message"].endswith(
        "vth bots schedules add father scan --every 5m --prompt-file prompts/scan.md"
    )

    dry = _run_pbt(
        "bots",
        "schedules",
        "add",
        "father",
        "scan",
        "--every",
        "5m",
        "--prompt-file",
        "prompts/scan.md",
        "--dry-run",
        "--json",
        home=home,
        bot_id="father",
    )
    assert dry.returncode == 0, dry.stderr
    assert json.loads(dry.stdout)["data"]["saved"] is False
    assert not schedule_file(bots_root(home), "father").exists()


def test_bot_actor_below_the_frequency_limit_is_allowed(
    home: Path, pbt: Callable[..., Out]
) -> None:
    ok(pbt("bots", "list", "--json"))
    prompt = home / "bots" / "father" / "files" / "scan.md"
    prompt.parent.mkdir(parents=True, exist_ok=True)
    prompt.write_text("Scan.\n", encoding="utf-8")

    out = _run_pbt(
        "bots",
        "schedules",
        "add",
        "father",
        "scan",
        "--every",
        "6h",
        "--prompt-file",
        "scan.md",
        "--json",
        home=home,
        bot_id="father",
    )

    assert out.returncode == 0, out.stdout + out.stderr
    data = json.loads(out.stdout)["data"]
    assert data["saved"] is True
    assert data["fires_per_day"] == 4
    assert data["created_by"] == "father"


# -- writes stay inside the home ------------------------------------------------------------------


def _files(root: Path) -> dict[str, tuple[int, int]]:
    """Every file below the root with its size and its modification time."""
    found: dict[str, tuple[int, int]] = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        info = path.stat()
        found[str(path)] = (info.st_size, info.st_mtime_ns)
    return found


def test_schedules_writes_stay_inside(home: Path, pbt: Callable[..., Out]) -> None:
    ok(pbt("bots", "list", "--json"))
    make_bot(pbt, "analyst")
    ok(
        pbt(
            "bots",
            "files",
            "write",
            "analyst",
            "prompts/brief.md",
            "-",
            "--json",
            input="Do it.\n",
        )
    )
    before = _files(home)

    pbt("bots", "schedules", "list", "--json")
    pbt(
        "bots",
        "schedules",
        "add",
        "analyst",
        "daily",
        "--prompt-file",
        "prompts/brief.md",
        "--every",
        "2h",
        "--json",
    )
    pbt("bots", "schedules", "show", "analyst", "daily", "--json")
    pbt("bots", "schedules", "edit", "analyst", "daily", "--name", "Daily", "--json")
    pbt("bots", "schedules", "pause", "analyst", "daily", "--json")
    pbt("bots", "schedules", "resume", "analyst", "daily", "--json")
    pbt("bots", "schedules", "pause", "--all", "--json")
    pbt("bots", "schedules", "resume", "--all", "--json")
    pbt("bots", "schedules", "preview", "--every", "2h", "--json")
    pbt("bots", "schedules", "status", "--json")
    pbt("bots", "schedules", "config", "--max-concurrent", "3", "--json")
    pbt("bots", "schedules", "delete", "analyst", "daily", "--json")

    after = _files(home)
    changed = [path for path, info in after.items() if before.get(path) != info]
    assert changed, "the commands wrote nothing"
    outside = [path for path in changed if not path.startswith(str(home / "bots") + "/")]
    assert not outside, f"files written outside the bots directory: {outside}"


# -- ids from names, the repeat options and recent runs (D-129, D-130) ----------------------------


@pytest.mark.parametrize("positionals", [["analyst", "-"], ["--", "analyst", "-"]])
def test_schedules_add_without_an_id_answers_the_made_id(
    pbt: Callable[..., Out], home: Path, positionals: list[str]
) -> None:
    make_bot(pbt, "analyst")
    # --home stands before the positionals: after ``--`` every word is one of them.
    argv = ["bots", "schedules", "add", "--name", "Báo cáo sáng", "--every", "2h", "--json"]
    argv += ["--home", str(home), *positionals]

    def add() -> dict[str, Any]:
        result = CliRunner().invoke(app, argv, input="Write.")
        return ok(Out(result.exit_code, result.stdout, result.stderr))

    first, second = add(), add()

    assert [first["id"], second["id"]] == ["bao-cao-sang", "bao-cao-sang-2"]
    assert first["name"] == "Báo cáo sáng"
    assert first["prompt"] == "Write."


def test_schedules_add_without_an_id_in_text_names_the_made_id(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    out = pbt(
        "bots", "schedules", "add", "analyst", "-", "--name", "Night scan", "--every", "2h",
        input="Scan.",
    )  # fmt: skip

    assert out.code == 0, out.stderr
    assert out.stdout.startswith("Added schedule night-scan to analyst; next run ")


def test_schedules_add_without_an_id_needs_a_name(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    got = error(
        pbt("bots", "schedules", "add", "analyst", "-", "--every", "2h", "--json", input="x")
    )

    assert got["code"] == "SCHEDULE_INVALID"
    assert got["details"]["reason"] == "name"


def test_schedules_add_edit_and_preview_with_repeat(pbt: Callable[..., Out]) -> None:
    make_bot(pbt, "analyst")

    added = ok(
        add_schedule(
            pbt,
            "analyst",
            "weekly",
            "--repeat",
            "weekly",
            "--time",
            "9:00",
            "--days",
            "wed,mon",
            "--tz",
            "Asia/Ho_Chi_Minh",
        )
    )
    assert added["trigger"] == {
        "kind": "repeat",
        "repeat": "weekly",
        "time": "09:00",
        "days": [1, 3],
        "month_day": None,
        "timezone": "Asia/Ho_Chi_Minh",
    }
    assert added["trigger_text"] == "Every Monday and Wednesday at 09:00 (Asia/Ho_Chi_Minh)"

    edited = ok(
        pbt(
            "bots",
            "schedules",
            "edit",
            "analyst",
            "weekly",
            "--repeat",
            "monthly",
            "--time",
            "08:30",
            "--month-day",
            "15",
            "--json",
        )
    )
    assert edited["trigger_text"] == "Every month on day 15 at 08:30 (UTC)"
    assert edited["trigger"]["month_day"] == 15

    preview = ok(
        pbt(
            "bots",
            "schedules",
            "preview",
            "--repeat",
            "weekdays",
            "--time",
            "08:00",
            "--count",
            "2",
            "--json",
        )
    )
    assert preview["trigger_text"] == "Every weekday at 08:00 (UTC)"
    assert preview["fires_per_day"] == 1
    assert len(preview["next_runs"]) == 2


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        (["--repeat", "daily"], "repeat"),
        (["--repeat", "weekly", "--time", "09:00"], "repeat"),
        (["--repeat", "daily", "--time", "25:00"], "time"),
        (["--every", "2h", "--time", "09:00"], "options"),
        (["--repeat", "daily", "--time", "09:00", "--every", "2h"], "trigger"),
    ],
)
def test_schedules_repeat_refusals(
    pbt: Callable[..., Out], options: list[str], reason: str
) -> None:
    make_bot(pbt, "analyst")

    got = error(add_schedule(pbt, "analyst", "daily", *options))

    assert got["code"] == "SCHEDULE_INVALID"
    assert got["details"]["reason"] == reason


@pytest.mark.parametrize("options", [["--time", "09:00"], ["--days", "mon"], ["--month-day", "1"]])
def test_schedules_edit_refuses_a_repeat_part_alone(
    pbt: Callable[..., Out], options: list[str]
) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))

    got = error(pbt("bots", "schedules", "edit", "analyst", "daily", *options, "--json"))

    assert got["code"] == "SCHEDULE_INVALID"
    assert got["details"]["reason"] == "trigger"


def test_schedules_show_and_list_have_the_recent_runs(pbt: Callable[..., Out], home: Path) -> None:
    make_bot(pbt, "analyst")
    ok(add_schedule(pbt, "analyst", "daily", "--every", "2h"))
    path = runs_file(bots_root(home), "analyst")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        _run_line("analyst", "daily", "daily.20261122T050000Z", "2026-11-22T05:00:00Z"),
        encoding="utf-8",
    )
    expected = [
        {
            "run_id": "daily.20261122T050000Z",
            "status": "running",
            "started_at": "2026-11-22T05:00:00Z",
            "finished_at": None,
        }
    ]

    assert (
        ok(pbt("bots", "schedules", "show", "analyst", "daily", "--json"))["recent_runs"]
        == expected
    )
    listed = ok(pbt("bots", "schedules", "list", "--json"))["items"]
    assert listed[0]["recent_runs"] == expected


def test_bot_actor_gate_repeats_the_command_without_an_id(
    home: Path, pbt: Callable[..., Out]
) -> None:
    ok(pbt("bots", "list", "--json"))
    prompt = home / "bots" / "father" / "files" / "prompts" / "scan.md"
    prompt.parent.mkdir(parents=True, exist_ok=True)
    prompt.write_text("Scan the new runs.\n", encoding="utf-8")

    out = _run_pbt(
        "bots", "schedules", "add", "father", "--name", "Scan", "--every", "5m",
        "--prompt-file", "prompts/scan.md", "--json",
        home=home,
        bot_id="father",
    )  # fmt: skip

    assert out.returncode == 1, out.stderr
    assert json.loads(out.stdout)["error"]["message"].endswith(
        "vth bots schedules add father --every 5m --prompt-file prompts/scan.md --name Scan"
    )


# -- command schedules: --command (Spec 32 sections 10.5 to 10.7, D-141) ---------------------------


def _register_command(home: Path, name: str = "fake-login") -> None:
    """Register a fake command of ``analyst`` the way the person's terminal does."""
    from datetime import UTC, datetime

    from vector_trading.services.bots.commands import CommandRegistry

    CommandRegistry(home, lambda: datetime.now(UTC)).register("analyst", name, program="/bin/true")


def test_schedules_add_a_command_schedule_with_dry_run_show_and_list(
    pbt: Callable[..., Out], home: Path
) -> None:
    make_bot(pbt, "analyst")
    _register_command(home)
    options = (
        "bots", "schedules", "add", "analyst", "login", "--command", "fake-login",
        "--repeat", "daily", "--time", "08:30", "--tz", "Asia/Ho_Chi_Minh",
    )  # fmt: skip
    dry = ok(pbt(*options, "--dry-run", "--json"))
    assert dry["saved"] is False
    assert (dry["kind"], dry["command"], dry["prompt"]) == ("command", "fake-login", None)
    assert len(dry["next_runs"]) == 5
    assert not _schedules_file(home, "analyst").exists()
    text = pbt(*options, "--dry-run")
    assert text.stdout.startswith("Dry run: schedule login of analyst would run at:")
    assert text.stdout.count("(Asia/Ho_Chi_Minh)") == 5

    added = ok(pbt(*options, "--json"))
    assert added["saved"] is True
    assert (added["kind"], added["command"], added["harness"]) == ("command", "fake-login", None)
    stored = _load_schedules(home, "analyst")["schedules"][0]
    assert (stored["kind"], stored["command"], stored["prompt"]) == ("command", "fake-login", None)

    shown = pbt("bots", "schedules", "show", "analyst", "login")
    assert shown.code == 0, shown.stderr
    lines = shown.stdout.splitlines()
    assert "None" not in shown.stdout
    assert any(line.startswith("kind") and line.endswith("command") for line in lines)
    assert any(line.startswith("command") and line.endswith("fake-login") for line in lines)
    assert not any(line.startswith("harness") for line in lines)
    assert shown.stdout.rstrip().endswith(")")  # the last next-run line, no prompt block

    items = ok(pbt("bots", "schedules", "list", "analyst", "--json"))["items"]
    assert [(i["id"], i["kind"], i["command"]) for i in items] == [
        ("login", "command", "fake-login")
    ]


@pytest.mark.parametrize(
    ("extra", "stdin", "dropped"),
    [
        (("-",), "Write the report.", "-"),
        (("--prompt-file", "prompts/p.md"), None, "--prompt-file"),
        (("--harness", "claude"), None, "--harness"),
        (("--model", "sonnet"), None, "--model"),
        (("--reasoning", "high"), None, "--reasoning"),
    ],
    ids=["stdin", "prompt-file", "harness", "model", "reasoning"],
)
def test_schedules_add_refuses_command_with_a_prompt_or_harness_option(
    pbt: Callable[..., Out], home: Path, extra: tuple[str, ...], stdin: str | None, dropped: str
) -> None:
    make_bot(pbt, "analyst")
    _register_command(home)
    found = error(
        pbt(
            "bots", "schedules", "add", "analyst", "login", "--command", "fake-login",
            "--every", "1d", *extra, "--json", input=stdin,
        )
    )  # fmt: skip
    assert found["code"] == "SCHEDULE_INVALID"
    assert found["details"]["reason"] == "kind"
    assert found["message"].endswith(f"drop {dropped}")
    assert not _schedules_file(home, "analyst").exists()


def test_schedules_add_command_that_is_not_registered(pbt: Callable[..., Out], home: Path) -> None:
    make_bot(pbt, "analyst")
    for dry in ((), ("--dry-run",)):
        found = error(
            pbt("bots", "schedules", "add", "analyst", "login", "--command", "nope",
                "--every", "1d", *dry, "--json")
        )  # fmt: skip
        assert "command 'nope' of bot 'analyst' is not registered" in found["message"]
    assert not _schedules_file(home, "analyst").exists()


def test_schedules_edit_changes_the_command_of_a_command_schedule(
    pbt: Callable[..., Out], home: Path
) -> None:
    make_bot(pbt, "analyst")
    _register_command(home, "fake-login")
    _register_command(home, "fake-other")
    ok(pbt("bots", "schedules", "add", "analyst", "login", "--command", "fake-login",
           "--every", "1d", "--json"))  # fmt: skip
    edited = ok(pbt("bots", "schedules", "edit", "analyst", "login", "--command", "fake-other",
                    "--json"))  # fmt: skip
    assert edited["command"] == "fake-other"
    for extra, stdin in ((("-",), "a prompt"), (("--clear-harness",), None)):
        found = error(
            pbt("bots", "schedules", "edit", "analyst", "login", "--command", "fake-login",
                *extra, "--json", input=stdin)
        )  # fmt: skip
        assert found["details"]["reason"] == "kind"
    ok(add_schedule(pbt, "analyst", "daily", "--every", "1d"))
    on_agent = error(
        pbt("bots", "schedules", "edit", "analyst", "daily", "--command", "fake-login", "--json")
    )
    assert on_agent["details"]["reason"] == "kind"
