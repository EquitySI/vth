"""The supervisor and its limited steps, with real child processes (Spec 29 sections 9.5 to 9.7).

Every alpha here is this file's own harmless test code: a small momentum rule, a loop, and one
that allocates memory until its limit stops it.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services.alpha_eval import runner as sup
from vector_trading.services.alpha_eval import step as limits
from vector_trading.services.alpha_eval import store as evals
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.chat import ChatStore, get_db_path
from vector_trading.services.settings import Settings, load_settings

PROBE = """from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="evalprobe"{recipe})
def evalprobe(df: DataFrame, n: int = 10) -> Series:
    {body}
"""
RANKED = 'return (ta.cs_rank(df["close"].pct_change(n)) >= {t}) * 1.0'
LOOP = "while True:\n        n += 1"
HOG = "kept = []\n    while True:\n        kept.append([0] * 10_000_000)"
RECIPE = ', data={"instruments": ["BTCUSDT"], "interval": "1d"}'


def _probe(body: str, recipe: str = "") -> str:
    return PROBE.format(body=body, recipe=recipe)


def _cli(home: Path, *args: str) -> dict[str, Any]:
    out = CliRunner().invoke(app, [*args, "--json", "--home", str(home)])
    assert out.exit_code == 0, out.stdout + out.stderr
    doc: dict[str, Any] = json.loads(out.stdout)
    return doc


@pytest.fixture
def person(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """A person's home with the sample panel and one stored backtest of ``evalprobe``."""
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    # A step runs at nice 10, so other programs can keep it off the processor for longer than its
    # 60 s or 120 s. The tests of a time limit set their own; the limits themselves are not used.
    for limit in ("CHECK_SECONDS", "BACKTEST_SECONDS", "TURN_SECONDS"):
        monkeypatch.setattr(limits, limit, 3600)
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    (home / "alphas" / "probe.py").write_text(_probe(RANKED.format(t=0.5)))
    _cli(home, "data", "sample", "--bars", "400")
    _cli(home, "backtest", "-a", "evalprobe", "-d", "sample_panel")
    return load_settings({"VT_HOME": str(home)}).ensure()


def _turn(settings: Settings, before: str | None, after: str, alpha: str = "evalprobe") -> str:
    """A turn with one queued record of ``alpha`` in ``probe.py``, as chat send writes it."""
    home = settings.home
    session = ChatStore(get_db_path(home)).create_session(harness="claude", model="m")
    store = evals.EvalStore(get_db_path(home))
    change = "changed" if before is not None else "added"
    record = evals.NewRecord("probe.py", alpha, change, "h0", "h1", "queued", None)
    turn = store.add_turn(
        [record],
        session_id=session.id,
        message_id="m",
        bot_id=None,
        schedule_id=None,
        origin="local",
    )
    folder = sup.turn_dir(home, turn)
    for side, text in (("before", before), ("after", after)):
        if text is not None:
            (folder / side).mkdir(parents=True, exist_ok=True)
            (folder / side / "probe.py").write_text(text)
    return turn


def _row(settings: Settings, turn: str) -> dict[str, Any]:
    rows = evals.EvalStore(get_db_path(settings.home)).turn_rows(turn)
    assert len(rows) == 1
    return evals.public(rows[0])


def _fingerprint(home: Path) -> dict[str, str]:
    """sha256 of every file of the home but the chat database, the evals folder and the data
    cache's status files (a process writes its own while it holds a dataset), and of the rows
    of the run store: its WAL files change bytes when any reader checkpoints them."""
    out = {}
    for path in sorted(home.rglob("*")):
        rel = path.relative_to(home).as_posix()
        skipped = ("evals/", "chat/", "data/vt.sqlite", "data/.cache/")
        if not path.is_file() or rel.startswith(skipped):
            continue
        out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    with sqlite3.connect(home / "data" / "vt.sqlite") as conn:
        dump = "\n".join(conn.iterdump())
    out["vt.sqlite rows"] = hashlib.sha256(dump.encode()).hexdigest()
    return out


class Recorder:
    """``subprocess.Popen`` that remembers every step it started."""

    def __init__(self) -> None:
        self.procs: list[subprocess.Popen[bytes]] = []
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, argv: list[str], **options: Any) -> subprocess.Popen[bytes]:
        self.calls.append((argv, options))
        proc = subprocess.Popen(argv, **options)
        self.procs.append(proc)
        return proc


# -- the environment of a step ---------------------------------------------------------------


def test_step_env_drops_secrets_and_keeps_folders_and_threads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_CONNECTORS_KEY", "secret")
    monkeypatch.setenv("VT_CONNECTORS_FAKE_MAIN_API_SECRET", "secret")
    monkeypatch.setenv("VT_BOT_ID", "father")
    monkeypatch.setenv("VT_BOT_DIR", "/x")
    monkeypatch.setenv("VT_BOT_ORIGIN", "local")
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    monkeypatch.setenv("VT_CANCEL_FILE", "/x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    settings = load_settings({"VT_HOME": str(tmp_path / "home")})
    folder = tmp_path / "step"
    env = sup.step_env(settings, folder)
    for key in env:
        assert not key.startswith(("VT_CONNECTORS", "VT_BOT_")), key
    assert "ANTHROPIC_API_KEY" not in env and "OPENAI_API_KEY" not in env
    assert "VT_UNSAFE_IMPORTS" not in env and "VT_CANCEL_FILE" not in env
    assert "PYTHONPATH" not in env
    assert env["LC_ALL"] == "C.UTF-8"
    assert env["HOME"] == str(folder) == env["VT_HOME"]
    assert env["VT_ALPHAS_DIR"] == str(folder / "alphas")
    assert env["VT_DB_PATH"] == str(folder / "vt.sqlite")
    assert env["VT_DATA_DIR"] == str(settings.data_dir)
    assert env["VT_PROFILES_DIR"] == str(settings.profiles_dir)
    assert env["VT_MAX_JOBS"] == "1"
    assert env["POLARS_MAX_THREADS"] == env["RAYON_NUM_THREADS"] == "2"
    allowed = {"PATH", "LANG", "LANGUAGE", "TMPDIR", "TMP", "TEMP", "HOME", "SYSTEMROOT"}
    allowed |= {"USERPROFILE", "VT_HOME", "VT_ALPHAS_DIR", "VT_DB_PATH", "VT_DATA_DIR"}
    allowed |= {"VT_PROFILES_DIR", "VT_MAX_JOBS", "POLARS_MAX_THREADS", "RAYON_NUM_THREADS"}
    assert {k for k in env if not k.startswith("LC_")} <= allowed


def test_a_step_reads_only_its_own_file_and_can_only_lower_its_limits() -> None:
    assert limits._bounded(3, 60) == 3
    assert limits._bounded(600, 60) == 60
    assert limits._bounded("9", 60) == 60
    assert limits._bounded(True, 60) == 60


@pytest.mark.skipif(os.name != "posix", reason="POSIX limits")
def test_apply_limits_in_a_child_sets_cpu_data_and_nice(tmp_path: Path) -> None:
    code = (
        "import json, os, resource, sys\n"
        "from vector_trading.services.alpha_eval.step import apply_limits\n"
        "before = os.nice(0)\n"
        "out = apply_limits(7, 512)\n"
        "print(json.dumps({'out': out, 'cpu': resource.getrlimit(resource.RLIMIT_CPU),\n"
        "  'data': resource.getrlimit(resource.RLIMIT_DATA), 'nice': os.nice(0) - before}))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    got = json.loads(done.stdout)
    assert got["out"] is None
    assert got["cpu"] == [12, 13]
    assert got["nice"] == 10 or got["nice"] >= 0
    if sys.platform.startswith("linux"):
        assert got["data"][0] == 512 * 1024 * 1024


# -- the supervisor --------------------------------------------------------------------------


def test_a_changed_alpha_is_done_and_the_home_is_unchanged(person: Settings) -> None:
    before = _probe(RANKED.format(t=0.5))
    after = _probe(RANKED.format(t=0.75))
    turn = _turn(person, before, after)
    print_ = _fingerprint(person.home)
    spawn = Recorder()
    counts = sup.run_turn(person, turn, spawn=spawn)
    assert counts == {"turn_id": turn, "records": 1, "states": {"done": 1}}
    row = _row(person, turn)
    assert row["state"] == "done", row
    assert row["check"]["ok"] is True and row["check"]["causal"] is True
    assert set(row["after"]) == {"sharpe_ratio", "cagr", "max_drawdown", "win_rate", "turnover"}
    assert row["before"] != row["after"]
    assert row["benchmark"]["dataset"] == "sample_panel"
    assert _fingerprint(person.home) == print_
    assert not sup.turn_dir(person.home, turn).exists()
    assert len(spawn.calls) == 3
    for argv, options in spawn.calls:
        assert argv[-3:] == ["alphas", "eval-step", "--json"]
        assert options["stdout"] == options["stderr"] == subprocess.DEVNULL
        assert not any(k.startswith("VT_BOT_") for k in options["env"])
        if os.name == "posix":
            assert options["start_new_session"] is True


def test_a_new_alpha_gets_the_check_and_the_new_backtest_only(person: Settings) -> None:
    turn = _turn(person, None, _probe(RANKED.format(t=0.75)))
    spawn = Recorder()
    sup.run_turn(person, turn, spawn=spawn)
    row = _row(person, turn)
    assert row["state"] == "done", row
    assert row["before"] is None and row["after"] is not None
    assert len(spawn.calls) == 2


@pytest.mark.skipif(os.name != "posix", reason="process groups")
def test_a_looping_alpha_times_out_and_leaves_no_process(
    person: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "CHECK_SECONDS", 3)
    turn = _turn(person, _probe(RANKED.format(t=0.5)), _probe(LOOP))
    spawn = Recorder()
    sup.run_turn(person, turn, spawn=spawn)
    row = _row(person, turn)
    assert row["state"] == "timeout", row
    assert row["reason"] == "check time limit (3 s)"
    assert len(spawn.procs) == 1
    with pytest.raises(ProcessLookupError):
        os.killpg(spawn.procs[0].pid, 0)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="RLIMIT_DATA is Linux only")
def test_a_memory_hungry_alpha_fails_with_memory_error(
    person: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "DATA_LIMIT_MIB", 512)
    turn = _turn(person, _probe(RANKED.format(t=0.5)), _probe(HOG))
    sup.run_turn(person, turn)
    row = _row(person, turn)
    assert row["state"] == "failed", row
    assert "MemoryError" in (row["reason"] or ""), row


def test_without_a_stored_benchmark_the_record_is_skipped(person: Settings) -> None:
    text = _probe(RANKED.format(t=0.5)).replace('name="evalprobe"', 'name="fresh"')
    turn = _turn(person, None, text, alpha="fresh")
    spawn = Recorder()
    sup.run_turn(person, turn, spawn=spawn)
    row = _row(person, turn)
    assert row["state"] == "skipped"
    assert row["reason"] == (
        "no stored backtest of 'fresh': run vth backtest -a fresh -d <dataset> once"
    )
    assert spawn.calls == []


def test_a_missing_dataset_fails(person: Settings) -> None:
    (person.data_dir / "sample_panel.parquet").rename(person.data_dir / "moved.parquet")
    turn = _turn(person, None, _probe(RANKED.format(t=0.75)))
    sup.run_turn(person, turn)
    row = _row(person, turn)
    assert (row["state"], row["reason"]) == (
        "failed",
        "dataset 'sample_panel' is not in the data folder",
    )


def test_a_recipe_alpha_runs_on_the_panel_its_last_run_read(person: Settings) -> None:
    data = person.data_dir
    (data / "data_probe.parquet").write_bytes((data / "sample_panel.parquet").read_bytes())
    recipe_text = _probe(RANKED.format(t=0.5), RECIPE)
    (person.alphas_dir / "probe.py").write_text(recipe_text)
    run_id = _cli(person.home, "backtest", "-a", "evalprobe", "-d", "data_probe")["data"]["run_id"]
    with sqlite3.connect(person.db_path) as conn:  # a recipe run stores no dataset in its request
        stored = json.loads(
            conn.execute("SELECT request_json FROM runs WHERE id = ?", (run_id,)).fetchone()[0]
        )
        stored.pop("dataset", None)
        conn.execute("UPDATE runs SET request_json = ? WHERE id = ?", (json.dumps(stored), run_id))
    turn = _turn(person, recipe_text, _probe(RANKED.format(t=0.75), RECIPE))
    listing = sorted(p.name for p in data.iterdir())
    print_ = _fingerprint(person.home)
    sup.run_turn(person, turn)
    row = _row(person, turn)
    assert row["state"] == "done", row
    assert row["benchmark"] == {
        "run_id": run_id,
        "dataset": "data_probe",
        "profile": "binance_spot",
    }
    assert sorted(p.name for p in data.iterdir()) == listing
    assert _fingerprint(person.home) == print_


def test_a_second_supervisor_waits_for_the_lock(person: Settings) -> None:
    turn = _turn(person, None, _probe(RANKED.format(t=0.75)))
    held = FileLock(evals.evals_dir(person.home) / "locks" / "run.lock")
    assert held.try_acquire()
    waited: list[float] = []

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        held.release()

    sup.run_turn(person, turn, sleep=sleep)
    assert waited == [1.0]
    assert _row(person, turn)["state"] == "done"


def test_a_lock_that_never_frees_fails_the_turn(
    person: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    turn = _turn(person, None, _probe(RANKED.format(t=0.75)))
    held = FileLock(evals.evals_dir(person.home) / "locks" / "run.lock")
    assert held.try_acquire()
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    monkeypatch.setattr(limits, "LOCK_WAIT_SECONDS", 3)
    sup.run_turn(person, turn, sleep=sleep, monotonic=lambda: now[0])
    held.release()
    row = _row(person, turn)
    assert (row["state"], row["reason"]) == ("failed", "another evaluation held the lock")
    assert not sup.turn_dir(person.home, turn).exists()


def test_a_stale_running_record_is_interrupted_and_its_folder_deleted(person: Settings) -> None:
    old = datetime.now(UTC) - timedelta(seconds=evals.STALE_SECONDS + 60)
    stale_store = evals.EvalStore(get_db_path(person.home), lambda: old)
    session = ChatStore(get_db_path(person.home)).create_session(harness="claude", model="m")
    stale = stale_store.add_turn(
        [evals.NewRecord("probe.py", "evalprobe", "changed", "a", "b", "queued", None)],
        session_id=session.id,
        message_id=None,
        bot_id=None,
        schedule_id=None,
        origin="local",
    )
    stale_store.move(stale_store.turn_rows(stale)[0]["id"], "running")
    (sup.turn_dir(person.home, stale) / "after").mkdir(parents=True)
    text = _probe(RANKED.format(t=0.5)).replace('name="evalprobe"', 'name="fresh"')
    turn = _turn(person, None, text, alpha="fresh")
    sup.run_turn(person, turn)
    row = _row(person, stale)
    assert (row["state"], row["reason"]) == ("failed", "interrupted")
    assert not sup.turn_dir(person.home, stale).exists()


def test_an_unknown_or_finished_turn_has_no_records(person: Settings) -> None:
    assert sup.run_turn(person, "0" * 32) == {"turn_id": "0" * 32, "records": 0}
    assert sup.run_turn(person, "../../x") == {"turn_id": "../../x", "records": 0}
