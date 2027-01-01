"""The guard and command re-checks for a department head (Spec 32 sections 5.4, 5.6 to 5.8, 14.1)."""

from __future__ import annotations

import json
import os
import resource
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import vector_trading.services.bots.authority as authority
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.guard import FIX_CONFIRM, FIX_FORBIDDEN_HEAD
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat import ChatStore, get_db_path
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

REPO_ROOT = Path(__file__).resolve().parents[2]


def _clock() -> datetime:
    return datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)


def _run_pbt(
    *args: str,
    home: Path | None,
    bot_id: str | None = None,
    origin: str | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``pbt`` as a real process with the environment of a bot or the user."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    if home is not None:
        env["VT_HOME"] = str(home)
    else:
        env.pop("VT_HOME", None)
    if bot_id is not None:
        env["VT_BOT_ID"] = bot_id
    else:
        env.pop("VT_BOT_ID", None)
    if origin is not None:
        env["VT_BOT_ORIGIN"] = origin
    else:
        env.pop("VT_BOT_ORIGIN", None)

    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args],
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def _setup_org(tmp_path: Path) -> tuple[Path, BotStore, Departments]:
    """A home with research (head lead), ops (head opshead) and an unassigned bot."""
    home = tmp_path / "home"
    home.mkdir()
    departments = Departments(bots_root(home), _clock)
    store = BotStore(home, _clock, departments=departments)
    store.ensure_father()
    departments.create("research")
    departments.create("ops")
    for bot_id, department in (
        ("lead", "research"),
        ("scout", "research"),
        ("quant", "research"),
        ("opshead", "ops"),
        ("runner", "ops"),
    ):
        store.create(bot_id, name=bot_id.title(), department=department)
    store.create("loner", name="Loner")
    departments.edit("research", head="lead")
    departments.edit("ops", head="opshead")
    return home, store, departments


def _error(result: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    assert result.returncode == 1, result.stdout + result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is False
    return envelope["error"]


def _refusal(code: str, reason: str) -> tuple[str, str]:
    return code, reason


def _json_argv(argv: tuple[str, ...]) -> list[str]:
    """Put ``--json`` before ``--`` so it stays an option (the prompt text follows ``--``)."""
    args = list(argv)
    if "--" in args:
        index = args.index("--")
        return [*args[:index], "--json", *args[index:]]
    return [*args, "--json"]


@pytest.mark.parametrize(
    "argv",
    [
        ("bots", "show", "scout", "--json"),
        ("bots", "list", "--department", "research", "--json"),
        ("departments", "show", "research", "--json"),
        ("chat", "sessions", "list", "--bot", "scout", "--json"),
        ("bots", "audit", "--target", "scout", "--json"),
        ("bots", "schedules", "list", "--department", "research", "--json"),
        ("bots", "schedules", "preview", "--every", "1h", "--json"),
        ("bots", "schedules", "runs", "scout", "--json"),
        ("bots", "memory", "append", "--json", "--", "scout", "a member note"),
        ("bots", "edit", "scout", "--model", "sonnet", "--json"),
        ("bots", "disable", "scout", "--json"),
        ("bots", "move", "scout", "--unassigned", "--json"),
        ("bots", "create", "helper", "--department", "research", "--name", "Helper", "--json"),
    ],
)
def test_head_allowed_rows_run_in_a_real_process(tmp_path: Path, argv: tuple[str, ...]) -> None:
    """Each allowed row of the head scope passes the guard and the command (Spec 32 5.4)."""
    home, _store, _departments = _setup_org(tmp_path)

    result = _run_pbt(*argv, home=home, bot_id="lead")

    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["ok"] is True


@pytest.mark.parametrize(
    ("argv", "code", "reason"),
    [
        (("bots", "show", "runner"), "BOT_FORBIDDEN", "department"),
        (("bots", "show", "father"), "BOT_FORBIDDEN", "department"),
        (("bots", "show", "loner"), "BOT_FORBIDDEN", "department"),
        (("bots", "files", "list", "runner"), "BOT_FORBIDDEN", "department"),
        (("bots", "edit", "lead", "--name", "X"), "BOT_FORBIDDEN", "self"),
        (("bots", "disable", "lead"), "BOT_FORBIDDEN", "self"),
        (
            (
                "bots",
                "list",
            ),
            "BOT_FORBIDDEN",
            "bound",
        ),
        (
            (
                "bots",
                "audit",
            ),
            "BOT_FORBIDDEN",
            "bound",
        ),
        (("bots", "delete", "scout"), "BOT_CONFIRM_REQUIRED", "confirm"),
        (("bots", "delete", "runner"), "BOT_FORBIDDEN", "department"),
        (("bots", "move", "scout", "--department", "ops"), "BOT_FORBIDDEN", "department"),
        (("bots", "create", "helper", "--department", "ops"), "BOT_FORBIDDEN", "department"),
        (("bots", "create", "helper"), "BOT_FORBIDDEN", "bound"),
        (
            ("chat", "send", "--bot", "runner", "--new", "--", "new", "t"),
            "BOT_FORBIDDEN",
            "department",
        ),
        (("chat", "send", "--bot", "scout", "--", "s_1", "t"), "BOT_FORBIDDEN", "option"),
        (("chat", "sessions", "list", "--bot", "father"), "BOT_FORBIDDEN", "department"),
        (
            (
                "bots",
                "schedules",
                "list",
            ),
            "BOT_FORBIDDEN",
            "bound",
        ),
        (("bots", "schedules", "pause", "--all"), "BOT_FORBIDDEN", "option"),
        (("bots", "schedules", "run-due"), "BOT_FORBIDDEN", "command"),
        (("departments", "edit", "research", "--head", "scout"), "BOT_FORBIDDEN", "command"),
    ],
)
def test_head_refused_rows_run_in_a_real_process(
    tmp_path: Path, argv: tuple[str, ...], code: str, reason: str
) -> None:
    """Each refused row of the head scope reports its code and reason (Spec 32 14.2)."""
    home, _store, _departments = _setup_org(tmp_path)

    result = _run_pbt(*_json_argv(argv), home=home, bot_id="lead")

    error = _error(result)
    assert (error["code"], error["details"]["reason"]) == _refusal(code, reason)
    if code == "BOT_FORBIDDEN":
        assert error["details"]["bot"] == "lead"


def test_head_fix_lines_follow_the_role(tmp_path: Path) -> None:
    """A head's text refusal asks the chief of staff, and its confirm text is unchanged (4.1)."""
    home, _store, _departments = _setup_org(tmp_path)

    forbidden = _run_pbt("bots", "show", "runner", home=home, bot_id="lead")
    assert forbidden.returncode == 1
    assert forbidden.stderr.strip().endswith(f"Fix: {FIX_FORBIDDEN_HEAD}")

    confirm = _run_pbt("bots", "delete", "scout", home=home, bot_id="lead")
    assert confirm.returncode == 1
    assert confirm.stderr.strip().endswith(f"Fix: {FIX_CONFIRM}")


def test_head_audit_lines_carry_actor_origin_and_target(tmp_path: Path) -> None:
    """Allowed and refused head calls are audited as ``bot:lead`` with the target (5.6)."""
    home, _store, _departments = _setup_org(tmp_path)

    assert _run_pbt("bots", "show", "scout", "--json", home=home, bot_id="lead").returncode == 0
    assert (
        _run_pbt(
            "bots", "list", "--department", "research", "--json", home=home, bot_id="lead"
        ).returncode
        == 0
    )
    assert (
        _run_pbt(
            "bots",
            "schedules",
            "list",
            "--department",
            "research",
            "--json",
            home=home,
            bot_id="lead",
        ).returncode
        == 0
    )
    assert (
        _run_pbt(
            "bots", "audit", "--target", "scout", "--json", home=home, bot_id="lead"
        ).returncode
        == 0
    )
    assert _run_pbt("bots", "show", "runner", "--json", home=home, bot_id="lead").returncode == 1

    audit = BotAudit(bots_root(home), _clock)
    entries = audit.read(limit=50, actor="bot:lead")

    allowed = next(
        entry
        for entry in entries
        if entry["kind"] == "command"
        and entry["command"] == "bots show"
        and entry["target"] == "scout"
    )
    assert allowed["ok"] is True
    assert allowed["origin"] == "local"

    by_department = [
        entry for entry in entries if entry["kind"] == "command" and entry["target"] == "research"
    ]
    assert {entry["command"] for entry in by_department} >= {
        "bots list",
        "bots schedules list",
    }

    audited = next(
        entry
        for entry in entries
        if entry["kind"] == "command" and entry["command"] == "bots audit"
    )
    assert audited["target"] == "scout"

    refused = next(
        entry for entry in entries if entry["kind"] == "refused" and entry["command"] == "bots show"
    )
    assert refused["target"] == "runner"
    assert refused["code"] == "BOT_FORBIDDEN"
    assert refused["ok"] is False


def test_head_origin_rules_are_enforced_and_audited(tmp_path: Path) -> None:
    """The schedule origin refuses chaining and changes, and the audit records it (5.4, 5.6)."""
    home, _store, _departments = _setup_org(tmp_path)

    allowed = _run_pbt(
        "bots",
        "memory",
        "append",
        "scout",
        "scheduled note",
        "--json",
        home=home,
        bot_id="lead",
        origin="schedule",
    )
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr

    chained = _run_pbt(
        "chat",
        "send",
        "--bot",
        "scout",
        "--new",
        "--json",
        "--",
        "new",
        "t",
        home=home,
        bot_id="lead",
        origin="schedule",
    )
    assert _error(chained)["details"]["reason"] == "schedule"

    changed = _run_pbt(
        "bots",
        "schedules",
        "add",
        "scout",
        "daily",
        "--every",
        "1h",
        "-",
        "--json",
        home=home,
        bot_id="lead",
        origin="schedule",
        stdin="Write the daily note.",
    )
    error = _error(changed)
    assert error["code"] == "BOT_CONFIRM_REQUIRED"
    assert error["details"]["reason"] == "schedule"

    entries = BotAudit(bots_root(home), _clock).read(limit=50, actor="bot:lead")
    scheduled = [
        entry for entry in entries if entry["kind"] == "refused" and entry["origin"] == "schedule"
    ]
    assert {entry["command"] for entry in scheduled} >= {"chat send", "bots schedules add"}


def test_demotion_takes_effect_on_the_next_command(tmp_path: Path) -> None:
    """After the head is cleared, the next command runs under the worker scope (5.6)."""
    home, _store, _departments = _setup_org(tmp_path)

    as_head = _run_pbt("bots", "show", "scout", "--json", home=home, bot_id="lead")
    assert as_head.returncode == 0

    demote = _run_pbt("departments", "edit", "research", "--clear-head", "--json", home=home)
    assert demote.returncode == 0, demote.stdout + demote.stderr

    as_worker = _run_pbt("bots", "show", "scout", "--json", home=home, bot_id="lead")
    assert _error(as_worker)["details"]["reason"] == "bound"


def test_command_rechecks_after_the_guard_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A head demoted after the guard ran is refused inside the lock (5.8)."""
    home, store, _departments = _setup_org(tmp_path)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    shared = runner.Shared(settings, None, None, extra={})
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setenv("VT_BOT_ID", "lead")
    monkeypatch.setattr(
        authority,
        "role_of",
        lambda _root, bot_id: authority.RoleInfo("worker", bot_id, "research", ()),
    )

    envelope = runner.run_in_process(
        root_command(),
        ["bots", "edit", "scout", "--name", "Changed", "--json"],
        shared=shared,
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "BOT_FORBIDDEN"
    assert envelope["error"]["details"]["reason"] == "bound"
    assert store.get("scout").name == "Scout"


def test_move_rechecks_the_department_inside_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Moving a member into another department is refused after a stale guard (5.8)."""
    home, _store, departments = _setup_org(tmp_path)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    shared = runner.Shared(settings, None, None, extra={})
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setenv("VT_BOT_ID", "lead")
    monkeypatch.setattr(
        authority,
        "role_of",
        lambda _root, bot_id: authority.RoleInfo(
            "head", bot_id, "research", ("lead", "scout", "quant")
        ),
    )

    envelope = runner.run_in_process(
        root_command(),
        ["bots", "move", "scout", "--department", "ops", "--json"],
        shared=shared,
    )

    assert envelope["ok"] is False
    assert envelope["error"]["details"]["reason"] == "department"
    research = next(dept for dept in departments.load().departments if dept.id == "research")
    assert "scout" in research.members


def test_head_reads_member_sessions_and_not_other_departments(tmp_path: Path) -> None:
    """``chat sessions show`` accepts a member and refuses another department (5.7)."""
    home, _store, _departments = _setup_org(tmp_path)
    chats = ChatStore(get_db_path(home))
    own = chats.create_session("claude", "sonnet", title="Own", bot_id="lead")
    member = chats.create_session("claude", "sonnet", title="Member", bot_id="scout")
    other = chats.create_session("claude", "sonnet", title="Other", bot_id="runner")
    plain = chats.create_session("claude", "sonnet", title="Plain")

    for session_id in (own.id, member.id):
        result = _run_pbt(
            "chat", "sessions", "show", session_id, "--json", home=home, bot_id="lead"
        )
        assert result.returncode == 0, result.stdout + result.stderr

    for session_id in (other.id, plain.id):
        result = _run_pbt(
            "chat", "sessions", "show", session_id, "--json", home=home, bot_id="lead"
        )
        error = _error(result)
        assert error["code"] == "BOT_FORBIDDEN"
        assert error["details"]["reason"] == "session"


def test_head_delegates_rechecks_the_member_before_creating_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``chat send`` by a demoted head is refused before a session exists (5.7)."""
    home, _store, _departments = _setup_org(tmp_path)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    shared = runner.Shared(settings, None, None, extra={})
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setenv("VT_BOT_ID", "lead")
    monkeypatch.setattr(
        authority,
        "role_of",
        lambda _root, bot_id: authority.RoleInfo(
            "head", bot_id, "research", ("lead", "scout", "quant")
        ),
    )

    envelope = runner.run_in_process(
        root_command(),
        ["chat", "send", "--bot", "runner", "--new", "--json", "--", "new", "task"],
        shared=shared,
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "BOT_FORBIDDEN"
    assert envelope["error"]["details"]["reason"] == "department"
    assert ChatStore(get_db_path(home)).list_sessions(bot_id="runner") == []


# The calibration is a start-up of the same kind as the measured one: a new interpreter that imports
# standard library modules, whose cost our code cannot change. Each ``pbt --help`` run is divided
# by the calibration run just before it, so both see the same load, and the median ratio is judged.
# That median is about 1.2 to 1.6 on a quiet or a busy host; 2.0 catches a start-up that is about
# half as slow again.
_CALIBRATION = (
    "import argparse, asyncio, csv, dataclasses, decimal, email.message, http.client, json, "
    "logging.handlers, sqlite3, tarfile, tomllib, urllib.request, xml.etree.ElementTree, zipfile"
)
MAX_HELP_TO_CALIBRATION = 2.0
_BUDGET_PAIRS = 15


def _child_cpu_seconds(argv: list[str], env: dict[str, str]) -> float:
    """CPU time (user + system) spent by one child process."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    subprocess.run(argv, env=env, capture_output=True, check=False)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)


def _format_loadavg() -> str:
    """Return host 1/5/15m load averages when available, else 'unavailable'."""
    getloadavg = getattr(os, "getloadavg", None)
    if getloadavg is None:
        return "unavailable"
    try:
        one, five, fifteen = getloadavg()
    except OSError:
        return "unavailable"
    return f"{one:.2f}, {five:.2f}, {fifteen:.2f}"


HEAVY_MODULES = ("polars", "fastapi", "httpx", "uvicorn")

_IMPORT_PROBE = """
import json, runpy, sys
sys.argv = ["pbt", "--help"]
try:
    runpy.run_module("vector_trading.cli.main", run_name="__main__")
except SystemExit:
    pass
heavy = {heavy!r}
sys.stderr.write("\\nHEAVY=" + json.dumps(sorted(m for m in heavy if m in sys.modules)))
"""


def test_pbt_help_with_a_head_imports_no_heavy_modules(tmp_path: Path) -> None:
    """Deterministic guard: ``pbt --help`` must not import polars, fastapi, httpx or uvicorn."""
    home, _store, _departments = _setup_org(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    env["VT_BOT_ID"] = "lead"
    env.pop("VT_BOT_ORIGIN", None)
    res = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE.format(heavy=HEAVY_MODULES)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    marker = [line for line in res.stderr.splitlines() if line.startswith("HEAVY=")]
    assert marker, f"probe did not report its imports: {res.stderr!r}"
    loaded = json.loads(marker[-1].removeprefix("HEAVY="))
    assert loaded == [], f"pbt --help imported heavy modules at start-up: {loaded}"


def test_pbt_help_with_a_head_starts_under_budget(tmp_path: Path) -> None:
    """``pbt --help`` with a head's ``VT_BOT_ID`` stays within the start-up CPU budget (median).

    Wall-clock time and absolute CPU time both swell when other workers compile on the same host
    (shared cores, caches and clocks), so only the child's CPU time against the calibration run
    beside it counts. The import test above is the deterministic guard; this one catches expensive
    set-up work.
    """
    home, _store, _departments = _setup_org(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    env["VT_BOT_ID"] = "lead"
    env.pop("VT_BOT_ORIGIN", None)
    help_argv = [sys.executable, "-m", "vector_trading.cli.main", "--help"]
    ratios = []
    for _ in range(_BUDGET_PAIRS):
        calibration = _child_cpu_seconds([sys.executable, "-c", _CALIBRATION], env)
        ratios.append(_child_cpu_seconds(help_argv, env) / calibration)

    ratio = statistics.median(ratios)
    assert ratio < MAX_HELP_TO_CALIBRATION, (
        f"pbt --help start-up costs {ratio:.2f}x the calibration start-up (median of "
        f"{[round(r, 2) for r in ratios]}), limit {MAX_HELP_TO_CALIBRATION}x, "
        f"host loadavg={_format_loadavg()}"
    )
