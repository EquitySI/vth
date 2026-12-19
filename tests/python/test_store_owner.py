"""Who owns a running run (Spec 12 section 5.1): opening the store from another process leaves a
live run and its steps alone; only a run whose process died is marked ``interrupted``.

Each test starts its own child processes on a store in a temporary home and stops only them.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services import store_migrate
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

RUN = "a1a1a1a1b2b2b2b2"

#: Process A: creates a run, writes one step, then one more step per line read on stdin.
OWNER = """
import sys
from pathlib import Path
from vector_trading.services.store import Store
store = Store(Path(sys.argv[1]))
store.create_run(sys.argv[2], "optimization", {"objective": "sharpe_ratio"}, alpha="a1")
def step(i):
    store.add_step(sys.argv[2], {
        "idx": i, "params_hash": f"h{i}", "params_json": "{}", "error": None, "eligible": 1,
        "rank": None, "seconds": 0.1, "metrics_json": "{}", "test_metrics_json": None,
        **{k: None for k in (
            "sharpe_ratio", "sortino_ratio", "calmar_ratio", "cagr", "total_return",
            "annual_volatility", "max_drawdown", "win_rate", "profit_factor", "trades",
            "turnover", "fee_rate", "test_sharpe_ratio", "test_cagr", "test_total_return",
            "test_max_drawdown", "test_trades")},
    })
step(0)
print("ready", flush=True)
for i, line in enumerate(sys.stdin, start=1):
    step(i)
    print("stepped", flush=True)
"""

#: Holds the write lock of the file named by argv[1] until stdin closes.
WRITER = """
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute("BEGIN IMMEDIATE")
print("locked", flush=True)
sys.stdin.read()
conn.execute("ROLLBACK")
"""


def _environ(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update({"HOME": str(home.parent), "VT_HOME": str(home)})
    return env


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "vt"
    (home / "alphas").mkdir(parents=True)
    return home


@pytest.fixture
def db(home: Path) -> Path:
    path: Path = load_settings({"VT_HOME": str(home)}).db_path
    Store(path).close()
    return path


def _start(home: Path, script: str, *args: str) -> subprocess.Popen[str]:
    child = subprocess.Popen(
        [sys.executable, "-c", script, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=_environ(home),
    )
    return child


@pytest.fixture
def children() -> Iterator[list[subprocess.Popen[str]]]:
    started: list[subprocess.Popen[str]] = []
    yield started
    for child in started:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=30)
        for stream in (child.stdin, child.stdout, child.stderr):
            if stream is not None:
                stream.close()


def _line(child: subprocess.Popen[str]) -> str:
    assert child.stdout is not None
    line = child.stdout.readline().strip()
    if not line:
        assert child.stderr is not None
        child.wait(timeout=30)
        pytest.fail(f"the child stopped: {child.stderr.read()}")
    return line


def _cli(home: Path, *args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *args, "--json"],
        capture_output=True,
        text=True,
        env=_environ(home),
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
    )


def _listed(home: Path) -> dict[str, Any]:
    done = _cli(home, "runs", "list")
    assert done.returncode == 0, done.stderr
    items = json.loads(done.stdout)["data"]["items"]
    return {item["id"]: (item["state"], item["error"]) for item in items}


def _steps(db: Path, run_id: str) -> list[int]:
    with closing(sqlite3.connect(db)) as conn:
        rows = conn.execute("SELECT idx FROM run_steps WHERE run_id=? ORDER BY idx", (run_id,))
        return [r[0] for r in rows]


def test_a_live_run_keeps_running_with_its_steps_while_another_process_lists_and_shows(
    home: Path, db: Path, children: list[subprocess.Popen[str]]
) -> None:
    owner = _start(home, OWNER, str(db), RUN)
    children.append(owner)
    assert _line(owner) == "ready"
    assert _listed(home) == {RUN: ("running", None)}
    shown = _cli(home, "runs", "show", RUN[:8])
    assert shown.returncode == 0, shown.stderr
    assert json.loads(shown.stdout)["data"]["run"]["state"] == "running"
    assert owner.stdin is not None
    owner.stdin.write("next\n")
    owner.stdin.flush()
    assert _line(owner) == "stepped"
    assert _steps(db, RUN) == [0, 1]
    assert _listed(home) == {RUN: ("running", None)}


def test_after_its_process_is_killed_the_next_list_reads_the_run_interrupted(
    home: Path, db: Path, children: list[subprocess.Popen[str]]
) -> None:
    owner = _start(home, OWNER, str(db), RUN)
    children.append(owner)
    assert _line(owner) == "ready"
    owner.kill()
    owner.wait(timeout=30)
    assert _steps(db, RUN) == [0]
    assert _listed(home) == {RUN: ("failed", "interrupted")}
    assert _steps(db, RUN) == []


def test_other_commands_that_open_the_store_mark_nothing(
    home: Path, db: Path, children: list[subprocess.Popen[str]]
) -> None:
    owner = _start(home, OWNER, str(db), RUN)
    children.append(owner)
    assert _line(owner) == "ready"
    owner.kill()
    owner.wait(timeout=30)
    done = _cli(home, "alphas", "library")
    assert done.returncode == 0, done.stderr
    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute("SELECT state, error FROM runs WHERE id=?", (RUN,)).fetchone()
    assert row == ("running", None)
    assert _steps(db, RUN) == [0]


def test_a_list_while_another_process_holds_the_write_lock_does_not_wait_for_it(
    home: Path, db: Path, children: list[subprocess.Popen[str]]
) -> None:
    writer = _start(home, WRITER, str(db))
    children.append(writer)
    assert _line(writer) == "locked"
    assert _listed(home) == {}
    assert writer.poll() is None


def test_opening_a_file_whose_wal_switch_is_busy_waits_for_the_writer(tmp_path: Path) -> None:
    db = tmp_path / "vt.sqlite"
    store_migrate.migrate(db)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    writer = sqlite3.connect(db, isolation_level=None, check_same_thread=False)
    writer.execute("BEGIN IMMEDIATE")
    timer = threading.Timer(0.5, lambda: writer.execute("ROLLBACK"))
    timer.start()
    started = time.monotonic()
    try:
        store = Store(db)
    finally:
        timer.join()
        writer.close()
    assert time.monotonic() - started >= 0.4
    store.close()
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
