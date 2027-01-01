"""The turn hook of ``chat send`` (Spec 29 sections 9.3 and 9.5): a fake harness rewrites
``alphas/probe.py`` during the turn; the supervisor's start is recorded, and run in process."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_harness_program_caller import seed_harness, stand_in_harnesses
from tests.python.fake_harness_plugin import NAMES, made_harnesses
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.alpha_eval import runner as sup
from vector_trading.services.alpha_eval import step as limits
from vector_trading.services.alpha_eval import store as evals
from vector_trading.services.alpha_eval import turn as hook
from vector_trading.services.bots.paths import bots_root, schedule_file
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat import get_db_path
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBE = """from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="evalprobe")
def evalprobe(df: DataFrame, n: int = 10) -> Series:
    return (ta.cs_rank(df["close"].pct_change(n)) >= {t}) * 1.0
"""

FAKE = '''#!@PYTHON@
"""Fake claude: rewrites the probe alpha during the turn (or fails on FAIL)."""
import json
import pathlib
import sys

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake claude)")
    raise SystemExit(0)
prompt = args[args.index("-p") + 1] if "-p" in args else ""
if "FAIL" in prompt:
    sys.stderr.write("the fake harness exploded\\n")
    raise SystemExit(1)
probe = pathlib.Path(@PROBE@)
probe.write_text(probe.read_text().replace(">= 0.5", ">= 0.75") + "# " + prompt + "\\n")
print(json.dumps({"type": "system", "subtype": "init", "session_id": "conv-1"}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                  "result": "changed", "session_id": "conv-1"}), flush=True)
'''


class Spawns:
    """Records each supervisor start instead of running it."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.fail = fail

    def __call__(self, argv: list[str], **options: Any) -> Any:
        if self.fail:
            raise OSError("no process for you")
        self.calls.append((argv, options))
        return object()


@pytest.fixture
def setup(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Callable[..., Out], Spawns]:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    existing = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(p for p in (str(REPO_ROOT), existing) if p))
    probe = home / "alphas" / "probe.py"
    probe.write_text(PROBE.format(t=0.5))
    script = tmp_path / "fake_claude.py"
    script.write_text(
        FAKE.replace("@PYTHON@", sys.executable).replace("@PROBE@", json.dumps(str(probe)))
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    spawns = Spawns()
    monkeypatch.setattr(hook, "SPAWN", spawns)
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        argv = list(args)
        cut = argv.index("--") if "--" in argv else len(argv)
        argv = [*argv[:cut], "--home", str(home), *argv[cut:]]
        result = runner.invoke(app, argv, input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    # Only the fake harness may run: every real one on this computer is turned off.
    for name in NAMES:
        if name != "claude":
            assert run("chat", "harnesses", "set", name, "--disable", "--json").code == 0
    seed_harness(home, "claude", script)
    stand_in_harnesses(monkeypatch, claude="9.9.9 (fake claude)")  # the turn itself runs the fake
    store = BotStore(home, lambda: datetime(2026, 11, 30, tzinfo=UTC))
    store.ensure_father()
    store.edit("father", harness="claude")
    store.create("analyst", name="Analyst", harness="claude", platform_access="read")
    return run, spawns


def _switch_on(home: Path) -> None:
    evals.set_enabled(home, True)


def _send(run: Callable[..., Out], *head: str, text: str = "edit probe") -> dict[str, Any]:
    out = run("chat", "send", "--new", "--harness", "claude", *head, "--json", "--", text)
    assert out.code == 0, out.stdout + out.stderr
    data: dict[str, Any] = out.json()["data"]
    return data


def _rows(home: Path) -> list[dict[str, Any]]:
    return evals.EvalStore(get_db_path(home)).rows()


def test_the_switch_off_records_nothing(setup: Any, home: Path) -> None:
    run, spawns = setup
    data = _send(run)
    assert data["evaluation"] is None
    assert _rows(home) == []
    assert not (home / "evals").exists()
    assert spawns.calls == []


def _short_check(argv: list[str], **options: Any) -> Any:
    """Start a step as the supervisor does; a check tests 3 bars, not about 60 windows, each in a
    process of its own (the whole check has its own tests)."""
    path = Path(options["cwd"]) / limits.STEP_FILE
    body = json.loads(path.read_text())
    if body["kind"] == "check":
        body["request"]["check"] = {"samples": 3, "lookback": False}
        path.write_text(json.dumps(body))
    return subprocess.Popen(argv, **options)


def test_a_plain_local_chat_is_queued_and_then_done(
    setup: Any, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, spawns = setup
    assert run("data", "sample", "--bars", "400", "--json").code == 0
    assert run("backtest", "-a", "evalprobe", "-d", "sample_panel", "--json").code == 0
    _switch_on(home)
    data = _send(run)
    evaluation = data["evaluation"]
    assert evaluation["state"] == "queued"
    assert evaluation["alphas"] == [
        {"alpha": "evalprobe", "file": "probe.py", "state": "queued", "reason": None}
    ]
    turn = evaluation["turn_id"]
    [row] = _rows(home)
    assert row["message_id"] == data["message"]["id"]
    assert row["session_id"] == data["session"]["id"]
    assert (row["origin"], row["bot_id"], row["change"]) == ("local", None, "changed")
    [(argv, options)] = spawns.calls
    assert argv[-3:] == ["alphas", "eval-run", turn]
    assert not any(k.startswith("VT_BOT_") or k == "VT_CANCEL_FILE" for k in options["env"])
    assert options["env"]["VT_HOME"] == str(home.resolve())
    assert options["stdout"] == options["stderr"] == options["stdin"] == subprocess.DEVNULL
    assert options["close_fds"] is True
    if os.name == "posix":
        assert options["start_new_session"] is True
    folder = sup.turn_dir(home, turn)
    assert ">= 0.5" in (folder / "before" / "probe.py").read_text()
    assert ">= 0.75" in (folder / "after" / "probe.py").read_text()
    # A step runs at nice 10, so other programs can keep it off the processor for longer than its
    # 60 s or 120 s; the time limits have their own tests (test_alpha_eval_runner.py).
    for limit in ("CHECK_SECONDS", "BACKTEST_SECONDS", "TURN_SECONDS"):
        monkeypatch.setattr(limits, limit, 3600)
    counts = sup.run_turn(load_settings({"VT_HOME": str(home)}), turn, spawn=_short_check)
    assert counts["states"] == {"done": 1}, _rows(home)
    shown = evals.public(_rows(home)[0])
    assert shown["before"] is not None and shown["after"] is not None


def test_a_member_bot_turn_is_skipped(setup: Any, home: Path) -> None:
    run, spawns = setup
    _switch_on(home)
    data = _send(run, "--bot", "analyst")
    assert data["evaluation"]["state"] == "skipped"
    [row] = _rows(home)
    assert (row["state"], row["reason"], row["bot_id"]) == (
        "skipped",
        "bot scope: this bot may not run backtest or check",
        "analyst",
    )
    assert spawns.calls == []
    assert not (home / "evals" / data["evaluation"]["turn_id"]).exists()


def test_a_father_turn_is_queued(setup: Any, home: Path) -> None:
    run, spawns = setup
    _switch_on(home)
    data = _send(run, "--bot", "father")
    assert data["evaluation"]["state"] == "queued"
    assert _rows(home)[0]["bot_id"] == "father"
    assert len(spawns.calls) == 1


def test_the_father_starting_a_member_turn_is_skipped(
    setup: Any, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, spawns = setup
    _switch_on(home)
    monkeypatch.setenv("VT_BOT_ID", "father")
    data = _send(run, "--bot", "analyst", text="new")
    assert data["evaluation"]["alphas"][0]["state"] == "skipped"
    assert spawns.calls == []


def test_a_member_bot_calling_chat_send_is_skipped(
    setup: Any, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = hook.watch(
        load_settings({"VT_HOME": str(home)}),
        bot=None,
        origin="local",
        caller="analyst",
        schedule_id=None,
    )
    assert w is None
    _switch_on(home)
    w = hook.watch(
        load_settings({"VT_HOME": str(home)}),
        bot=None,
        origin="local",
        caller="analyst",
        schedule_id=None,
    )
    assert w is not None and w.reason == "started by bot 'analyst'"


def test_a_phone_turn_is_skipped_and_gets_no_evaluation(setup: Any, home: Path) -> None:
    run, spawns = setup
    _switch_on(home)
    session = run("chat", "sessions", "new", "--harness", "claude", "--json").json()["data"]["id"]
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(remote) as client:
        state: RemoteState = remote.state.remote
        code = state.store.create_code(ttl_seconds=300).code
        token = client.post(
            "/api/v1/remote/pair",
            json={"code": code, "device_name": "Phone", "platform": "ios"},
        ).json()["token"]
        body = client.post(
            "/api/v1/cli",
            headers={"Authorization": f"Bearer {token}"},
            json={"argv": ["chat", "send", "--", session, "from phone"]},
        ).json()
    assert body["ok"] is True, body
    assert body["data"]["evaluation"] is None
    [row] = _rows(home)
    assert (row["state"], row["reason"], row["origin"]) == (
        "skipped",
        "started from the phone",
        "remote",
    )
    assert spawns.calls == []


def test_a_spawn_that_fails_marks_the_records(
    setup: Any, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, _spawns = setup
    _switch_on(home)
    monkeypatch.setattr(hook, "SPAWN", Spawns(fail=True))
    data = _send(run)
    assert data["evaluation"]["alphas"][0]["state"] == "failed"
    [row] = _rows(home)
    assert (row["state"], row["reason"]) == ("failed", "could not start the evaluation")


def test_a_failed_turn_records_nothing(setup: Any, home: Path) -> None:
    run, spawns = setup
    _switch_on(home)
    out = run("chat", "send", "--new", "--harness", "claude", "--json", "--", "FAIL now")
    assert out.code != 0
    assert _rows(home) == []
    assert spawns.calls == []


#: Runs at the start of every Python that finds it first on ``PYTHONPATH``. The run of a schedule is
#: a ``vth`` of its own, which gives the harness 2 s to say its version; a busy machine can miss
#: that. The version is given here, and the turn itself runs the fake.
KNOWN_VERSION = """
import sys

if "vector_trading.cli.main" in sys.orig_argv:
    from vector_trading.services.chat import harness_find

    harness_find._version = lambda harness, path: "9.9.9 (fake claude)"
"""


def test_a_father_schedule_run_due_records_its_session(
    setup: Any, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, _spawns = setup
    (tmp_path / "start").mkdir()
    (tmp_path / "start" / "sitecustomize.py").write_text(KNOWN_VERSION, encoding="utf-8")
    monkeypatch.setenv(
        "PYTHONPATH", os.pathsep.join([str(tmp_path / "start"), os.environ["PYTHONPATH"]])
    )
    _switch_on(home)
    out = run(
        "bots",
        "schedules",
        "add",
        "father",
        "daily",
        "-",
        "--every",
        "1h",
        "--json",
        input="rewrite probe",
    )
    assert out.code == 0, out.stdout + out.stderr
    path = schedule_file(bots_root(home), "father")
    payload = json.loads(path.read_text())
    payload["schedules"][0]["state"]["next_run_at"] = "2026-11-22T16:00:00Z"
    path.write_text(json.dumps(payload))
    due = run("bots", "schedules", "run-due", "--now", "2026-11-22T16:00:10Z", "--json")
    assert due.code == 0, due.stdout + due.stderr
    [started] = due.json()["data"]["started"]
    assert started["status"] == "ok", started
    [row] = _rows(home)
    assert row["session_id"] == started["session_id"]
    assert row["message_id"] == started["message_id"]
    assert row["schedule_id"] == "daily"
    assert (row["origin"], row["bot_id"]) == ("schedule", "father")


def test_the_hook_and_the_supervisor_load_no_alpha_code() -> None:
    code = (
        "import sys\nimport vector_trading.services.alpha_eval.turn\n"
        "print(sorted(m for m in sys.modules if m.startswith(('_alpha_', "
        "'vector_trading.services.backtest', 'vector_trading.services.check'))))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"
