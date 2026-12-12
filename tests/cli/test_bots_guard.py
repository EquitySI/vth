"""Subprocess tests for the ``pbt`` entry-point guard (Spec 31 sections 5.4, 12.3, 13.1)."""

from __future__ import annotations

import ast
import json
import os
import resource
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.guard import FIX_CONFIRM, FIX_FORBIDDEN
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

REPO_ROOT = Path(__file__).resolve().parents[2]


def _clock() -> datetime:
    return datetime(2026, 11, 22, 5, 0, 0, tzinfo=UTC)


def _run_pbt(
    *args: str,
    home: Path | None,
    bot_id: str | None,
    origin: str | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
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


def _setup_home(tmp_path: Path) -> tuple[Path, BotStore]:
    home = tmp_path / "home"
    home.mkdir()
    store = BotStore(home, _clock)
    store.ensure_father()
    store.create("analyst", name="Analyst", platform_access="read")
    store.create("isolated", name="Isolated", platform_access="none")
    return home, store


def test_guard_module_imports_nothing_heavy() -> None:
    """guard.py imports only stdlib, cli.runner, remote.scopes, and light bots modules."""
    guard_path = REPO_ROOT / "vector_trading" / "services" / "bots" / "guard.py"
    tree = ast.parse(guard_path.read_text(encoding="utf-8"))
    allowed_vt = {
        "vector_trading.cli",
        "vector_trading.cli.runner",
        "vector_trading.services.remote",
        "vector_trading.services.remote.scopes",
        "vector_trading.services.bots.authority",
        "vector_trading.services.bots.departments",
        "vector_trading.services.bots.scopes",
        "vector_trading.services.bots.errors",
        "vector_trading.services.bots.audit",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("vector_trading"):
                    assert alias.name in allowed_vt
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("vector_trading")
        ):
            assert node.module in allowed_vt


def test_guard_knows_every_registered_harness() -> None:
    """The guard keeps its own copy of the harness ids, so a new driver must be added to it."""
    from vector_trading.services.bots.guard import _KNOWN_HARNESSES

    assert set(_KNOWN_HARNESSES) == set(KNOWN_DRIVERS)
    assert "pi" in _KNOWN_HARNESSES


def test_a_pi_bots_process_is_not_refused_as_an_unknown_bot(tmp_path: Path) -> None:
    """A bot whose harness is pi runs ``vth`` commands; the guard reads its bot.json as valid."""
    home, store = _setup_home(tmp_path)
    store.create("scout", name="Scout", platform_access="read", harness="pi")
    stored = json.loads((bots_root(home) / "scout" / "bot.json").read_text(encoding="utf-8"))
    assert stored["harness"]["name"] == "pi"

    shown = _run_pbt("bots", "show", "scout", "--json", home=home, bot_id="scout")

    assert shown.returncode == 0, shown.stdout + shown.stderr
    payload = json.loads(shown.stdout)
    assert payload["ok"] is True
    assert payload["data"]["id"] == "scout"


def test_guard_refuses_missing_home_and_unknown_or_corrupt_bot(tmp_path: Path) -> None:
    """Missing VT_HOME gives reason 'home'; bad or missing bot.json gives 'unknown-bot'."""
    home, _ = _setup_home(tmp_path)

    # 1. Missing VT_HOME
    no_home = _run_pbt("bots", "show", "analyst", "--json", home=None, bot_id="analyst")
    assert no_home.returncode == 1
    payload = json.loads(no_home.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "BOT_FORBIDDEN"
    assert payload["error"]["details"]["reason"] == "home"
    assert payload["error"]["details"]["bot"] == "analyst"

    # 2. Invalid bot id syntax in VT_BOT_ID
    bad_id = _run_pbt("bots", "list", "--json", home=home, bot_id="BAD_ID")
    assert bad_id.returncode == 1
    payload_bad = json.loads(bad_id.stdout)
    assert payload_bad["error"]["details"]["reason"] == "unknown-bot"

    # 3. Valid id that does not exist on disk
    ghost = _run_pbt("bots", "show", "ghost", "--json", home=home, bot_id="ghost")
    assert ghost.returncode == 1
    payload_ghost = json.loads(ghost.stdout)
    assert payload_ghost["error"]["details"]["reason"] == "unknown-bot"

    # 4. Broken bot.json on disk
    broken_dir = bots_root(home) / "broken"
    broken_dir.mkdir(parents=True)
    (broken_dir / "bot.json").write_text("{not-json", encoding="utf-8")
    broken = _run_pbt("bots", "show", "broken", "--json", home=home, bot_id="broken")
    assert broken.returncode == 1
    assert json.loads(broken.stdout)["error"]["details"]["reason"] == "unknown-bot"


def test_guard_bot_scope_refusals_and_allowed_commands_and_audit(tmp_path: Path) -> None:
    """Subprocesses with VT_BOT_ID=analyst enforce bot scope, output formats, and audit lines."""
    home, _ = _setup_home(tmp_path)
    audit = BotAudit(bots_root(home), _clock)

    # 1. Refused in --json mode (bound violation)
    ref_json = _run_pbt("bots", "show", "father", "--json", home=home, bot_id="analyst")
    assert ref_json.returncode == 1
    assert ref_json.stderr == ""
    env_json: dict[str, Any] = json.loads(ref_json.stdout)
    assert env_json == {
        "ok": False,
        "schema": "vt.error.v1",
        "error": {
            "code": "BOT_FORBIDDEN",
            "message": "'bots show' is not allowed for bot 'analyst' (bound)",
            "details": {"command": "bots show", "reason": "bound", "bot": "analyst"},
        },
    }

    # 2. Refused in text mode (command violation)
    ref_text = _run_pbt("bots", "list", home=home, bot_id="analyst")
    assert ref_text.returncode == 1
    assert ref_text.stdout == ""
    assert (
        ref_text.stderr.strip()
        == f"Error [BOT_FORBIDDEN]: 'bots list' is not allowed for bot 'analyst' (command)\n"
        f"Fix: {FIX_FORBIDDEN}"
    )

    # 3. Refused in --ndjson mode
    ref_ndjson = _run_pbt(
        "chat",
        "send",
        "--ndjson",
        "--new",
        "--",
        "new",
        "secret prompt",
        home=home,
        bot_id="analyst",
    )
    assert ref_ndjson.returncode == 1
    ev = json.loads(ref_ndjson.stdout.strip())
    assert ev["event"] == "error"
    assert ev["ok"] is False
    assert ev["error"]["code"] == "BOT_FORBIDDEN"
    assert ev["error"]["details"]["reason"] == "command"

    # 4. Refused platform command when platform_access == 'none'
    ref_access = _run_pbt("runs", "list", "--json", home=home, bot_id="isolated")
    assert ref_access.returncode == 1
    assert json.loads(ref_access.stdout)["error"]["details"] == {
        "command": "runs list",
        "reason": "access",
        "bot": "isolated",
    }

    # 5. Allowed own-bot command: bots memory append analyst -- "secret note text"
    ok_append = _run_pbt(
        "bots",
        "memory",
        "append",
        "--json",
        "--",
        "analyst",
        "secret note text",
        home=home,
        bot_id="analyst",
    )
    assert ok_append.returncode == 0, ok_append.stderr
    append_data = json.loads(ok_append.stdout)
    assert append_data["ok"] is True
    assert "secret note text" in append_data["data"]["line"]

    # 6. Allowed own-bot read command: bots show analyst --json
    ok_show = _run_pbt("bots", "show", "analyst", "--json", home=home, bot_id="analyst")
    assert ok_show.returncode == 0, ok_show.stderr
    assert json.loads(ok_show.stdout)["data"]["id"] == "analyst"

    # 7. Audit log has 'refused' and 'command' lines and never leaks note or prompt text
    raw_audit = (bots_root(home) / "audit.log").read_text(encoding="utf-8")
    assert "secret note text" not in raw_audit
    assert "secret prompt" not in raw_audit

    entries = audit.read(limit=50, actor="bot:analyst")
    kinds = [e["kind"] for e in entries]
    assert "refused" in kinds
    assert "command" in kinds

    cmd_show = next(e for e in entries if e["kind"] == "command" and e["command"] == "bots show")
    assert cmd_show["actor"] == "bot:analyst"
    assert cmd_show["origin"] == "local"
    assert cmd_show["target"] == "analyst"
    assert cmd_show["ok"] is True
    assert cmd_show["code"] is None
    assert cmd_show["exit"] == 0
    assert isinstance(cmd_show["duration_ms"], int)

    ref_show = next(e for e in entries if e["kind"] == "refused" and e["command"] == "bots show")
    assert ref_show["actor"] == "bot:analyst"
    assert ref_show["target"] == "father"
    assert ref_show["ok"] is False
    assert ref_show["code"] == "BOT_FORBIDDEN"
    assert ref_show["exit"] is None


def test_guard_father_scope_confirm_deny_remote_and_allowed(tmp_path: Path) -> None:
    """Subprocesses with VT_BOT_ID=father enforce confirm, deny, remote origin, and audit."""
    home, _ = _setup_home(tmp_path)
    audit = BotAudit(bots_root(home), _clock)

    # 1. Allowed command for Father
    ok_list = _run_pbt("bots", "list", "--json", home=home, bot_id="father")
    assert ok_list.returncode == 0, ok_list.stderr
    assert json.loads(ok_list.stdout)["ok"] is True

    # 2. Confirm-required command in text mode (checks Fix text)
    confirm_text = _run_pbt(
        "paper",
        "start",
        "--alpha",
        "momentum",
        "--feed",
        "replay:sample_panel",
        home=home,
        bot_id="father",
    )
    assert confirm_text.returncode == 1
    assert confirm_text.stdout == ""
    assert confirm_text.stderr.strip() == (
        "Error [BOT_CONFIRM_REQUIRED]: 'paper start' needs the user's confirmation; "
        "ask the user to run: vth paper start --alpha momentum --feed replay:sample_panel\n"
        f"Fix: {FIX_CONFIRM}"
    )

    # 3. Confirm-required command in --json mode (bots delete --purge)
    confirm_json = _run_pbt(
        "bots",
        "delete",
        "analyst",
        "--purge",
        "--json",
        home=home,
        bot_id="father",
    )
    assert confirm_json.returncode == 1
    c_env = json.loads(confirm_json.stdout)
    assert c_env["error"]["code"] == "BOT_CONFIRM_REQUIRED"
    assert c_env["error"]["details"] == {"command": "bots delete", "reason": "confirm"}

    # 4. Remote origin refuses non-REMOTE_ALLOWED with BOT_CONFIRM_REQUIRED reason 'remote'
    remote_ref = _run_pbt(
        "bots",
        "create",
        "scout",
        "--json",
        home=home,
        bot_id="father",
        origin="remote",
    )
    assert remote_ref.returncode == 1
    r_env = json.loads(remote_ref.stdout)
    assert r_env["error"]["code"] == "BOT_CONFIRM_REQUIRED"
    assert r_env["error"]["details"] == {"command": "bots create", "reason": "remote"}
    assert "not available while the user chats from a phone" in r_env["error"]["message"]

    # 5. Remote origin allows REMOTE_ALLOWED commands (e.g. bots agent show)
    remote_ok = _run_pbt(
        "bots",
        "agent",
        "show",
        "analyst",
        "--json",
        home=home,
        bot_id="father",
        origin="remote",
    )
    assert remote_ok.returncode == 0, remote_ok.stderr
    assert json.loads(remote_ok.stdout)["ok"] is True

    # 6. Audit records Father's command and refused lines with origin
    father_entries = audit.read(limit=20, actor="father")
    assert any(
        e["kind"] == "command" and e["command"] == "bots agent show" and e["origin"] == "remote"
        for e in father_entries
    )
    assert any(
        e["kind"] == "refused"
        and e["command"] == "bots create"
        and e["origin"] == "remote"
        and e["code"] == "BOT_CONFIRM_REQUIRED"
        for e in father_entries
    )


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


def test_pbt_help_with_vt_bot_id_imports_no_heavy_modules(tmp_path: Path) -> None:
    """Deterministic guard: ``pbt --help`` must not import polars, fastapi, httpx or uvicorn."""
    home, _ = _setup_home(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    env["VT_BOT_ID"] = "analyst"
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


def test_pbt_help_with_vt_bot_id_starts_under_budget(tmp_path: Path) -> None:
    """pbt --help with VT_BOT_ID set stays within the start-up CPU budget (median of paired runs).

    Wall-clock time and absolute CPU time both swell when other workers compile on the same host
    (shared cores, caches and clocks), so only the child's CPU time against the calibration run
    beside it counts. The import test above is the deterministic guard; this one catches expensive
    set-up work.
    """
    home, _ = _setup_home(tmp_path)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["VT_HOME"] = str(home)
    env["VT_BOT_ID"] = "analyst"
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


def test_guard_schedule_origin_refuses_and_audits(tmp_path: Path) -> None:
    """Origin ``schedule`` refuses runs and changes, and the audit line keeps the origin (5.6)."""
    home, _ = _setup_home(tmp_path)
    audit = BotAudit(bots_root(home), _clock)

    allowed = _run_pbt(
        "bots",
        "memory",
        "append",
        "analyst",
        "scheduled note",
        "--json",
        home=home,
        bot_id="analyst",
        origin="schedule",
    )
    assert allowed.returncode == 0, allowed.stderr

    run = _run_pbt(
        "bots",
        "schedules",
        "run",
        "analyst",
        "daily",
        "--json",
        home=home,
        bot_id="analyst",
        origin="schedule",
    )
    assert run.returncode == 1
    run_error = json.loads(run.stdout)["error"]
    assert run_error["code"] == "BOT_FORBIDDEN"
    assert run_error["details"] == {
        "command": "bots schedules run",
        "reason": "schedule",
        "bot": "analyst",
    }

    add = _run_pbt(
        "bots",
        "schedules",
        "add",
        "analyst",
        "daily",
        "--every",
        "1h",
        "-",
        "--json",
        home=home,
        bot_id="analyst",
        origin="schedule",
        stdin="Write the daily note.",
    )
    assert add.returncode == 1
    add_error = json.loads(add.stdout)["error"]
    assert add_error["code"] == "BOT_CONFIRM_REQUIRED"
    assert add_error["details"] == {"command": "bots schedules add", "reason": "schedule"}

    entries = audit.read(limit=20, actor="bot:analyst")
    command = next(
        entry
        for entry in entries
        if entry["kind"] == "command" and entry["command"] == "bots memory append"
    )
    assert command["origin"] == "schedule"
    assert command["target"] == "analyst"

    refused = [
        entry for entry in entries if entry["kind"] == "refused" and entry["origin"] == "schedule"
    ]
    assert {entry["command"] for entry in refused} >= {"bots schedules run"}
    run_line = next(entry for entry in refused if entry["command"] == "bots schedules run")
    assert run_line["target"] == "analyst"
    assert run_line["code"] == "BOT_FORBIDDEN"
