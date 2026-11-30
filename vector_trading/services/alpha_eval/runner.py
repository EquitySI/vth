"""The supervisor of one turn's evaluation (Spec 29 section 9.5).

``vth alphas eval-run TURN_ID`` calls :func:`run_turn`. The supervisor never loads alpha code:
each step is its own ``vth alphas eval-step`` child, in its own process group, with a stripped
environment and its own home. When a step's time runs out its group is killed.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vector_trading.services.alpha_eval import step as limits
from vector_trading.services.alpha_eval.store import EvalStore, evals_dir, utc_now
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.chat.drivers.base import terminate_process_tree
from vector_trading.services.chat.harnesses import get_db_path

__all__ = ["Spawn", "run_turn", "step_env", "turn_dir", "vth_argv"]

Spawn = Callable[..., Any]

_TURN_RE = re.compile(r"^[0-9a-f]{32}$")
_DATASET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_KEPT_ENV = ("PATH", "LANG", "LANGUAGE", "TMPDIR", "TMP", "TEMP")
_WINDOWS_ENV = ("SYSTEMROOT",)
LOCK_HELD = "another evaluation held the lock"
TURN_LIMIT = "turn time limit"


def vth_argv() -> list[str]:
    """The command that starts vth again: the frozen executable, or this Python with ``-m``."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "vector_trading.cli.main"]


def turn_dir(home: Path, turn_id: str) -> Path:
    """``<home>/evals/<turn id>``: the texts of the changed files and the step homes."""
    if not _TURN_RE.match(turn_id):
        raise ValueError(f"turn id {turn_id!r} is not 32 hex characters")
    return evals_dir(home) / turn_id


def step_env(settings: Any, folder: Path) -> dict[str, str]:
    """A step's whole environment: ``PATH``, the locale and temporary-folder variables, the
    step home as ``HOME`` and ``VT_HOME``, the person's data and profile folders, and the thread
    limits. Nothing else of the parent: no connector secret, no ``VT_BOT_*``, no harness key."""
    env = {k: v for k, v in os.environ.items() if k in _KEPT_ENV or k.startswith("LC_")}
    if os.name == "nt":
        env.update({k: os.environ[k] for k in _WINDOWS_ENV if k in os.environ})
        env["USERPROFILE"] = str(folder)
    env["HOME"] = str(folder)
    env.update(
        {
            "VT_HOME": str(folder),
            "VT_ALPHAS_DIR": str(folder / "alphas"),
            "VT_DB_PATH": str(folder / "vt.sqlite"),
            "VT_DATA_DIR": str(Path(settings.data_dir).resolve()),
            "VT_PROFILES_DIR": str(Path(settings.profiles_dir).resolve()),
            "VT_MAX_JOBS": "1",
            "POLARS_MAX_THREADS": str(limits.THREADS),
            "RAYON_NUM_THREADS": str(limits.THREADS),
        }
    )
    return env


@dataclass(frozen=True)
class _Benchmark:
    run_id: str
    request: dict[str, Any]


def _benchmark(db_path: Path, alpha: str) -> _Benchmark | None:
    """The newest succeeded file-based backtest of ``alpha``, read with ``mode=ro``."""
    if not db_path.is_file():
        return None
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        found = conn.execute(
            "SELECT id, dataset, request_json FROM runs WHERE kind = 'backtest' "
            "AND state = 'succeeded' AND alpha = ? ORDER BY created DESC, id DESC",
            (alpha,),
        ).fetchall()
    for run_id, dataset, request_json in found:
        try:
            request = json.loads(request_json)
        except ValueError:
            continue
        if not isinstance(request, dict) or request.get("source") or request.get("combine"):
            continue
        clean = {k: v for k, v in request.items() if k not in ("source", "unsafe_imports")}
        clean.pop("combine", None)
        clean["dataset"] = dataset
        clean["alpha"] = alpha
        return _Benchmark(str(run_id), clean)
    return None


def _in_data_folder(data_dir: Path, dataset: Any) -> bool:
    if not isinstance(dataset, str) or not _DATASET_RE.match(dataset):
        return False
    return any((data_dir / f"{dataset}{s}").is_file() for s in (".parquet", ".csv"))


def _exit_reason(code: int | None) -> str:
    if code == -24:
        return "CPU time limit"
    if code is not None and code < 0:
        return f"ended by signal {-code}"
    return f"exited with code {code}"


def _kill_group(proc: Any) -> None:
    """Kill whatever is left in the step's process group, then reap the step."""
    if os.name == "posix":
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        proc.wait(timeout=5)


class _Supervisor:
    def __init__(
        self,
        settings: Any,
        turn_id: str,
        spawn: Spawn,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
    ) -> None:
        self.settings = settings
        self.home = Path(settings.home)
        self.turn_id = turn_id
        self.folder = turn_dir(self.home, turn_id)
        self.spawn = spawn
        self.monotonic = monotonic
        self.store = EvalStore(get_db_path(self.home), clock)
        self.deadline = monotonic() + limits.TURN_SECONDS

    def run_record(self, row: dict[str, Any]) -> None:
        bench = _benchmark(Path(self.settings.db_path), row["alpha"])
        if bench is None:
            hint = (
                f"no stored backtest of '{row['alpha']}': run vth backtest -a {row['alpha']} "
                "-d <dataset> once"
            )
            self.store.move(row["id"], "skipped", reason=hint)
            return
        dataset = bench.request.get("dataset")
        if not _in_data_folder(Path(self.settings.data_dir), dataset):
            self.store.move(
                row["id"], "failed", reason=f"dataset '{dataset}' is not in the data folder"
            )
            return
        self.store.move(
            row["id"],
            "running",
            benchmark_run_id=bench.run_id,
            request_json=json.dumps(bench.request, sort_keys=True),
        )
        has_before = row["change"] == "changed" and self._defines_before(row)
        steps = [("check", "after", "check_json"), ("backtest", "after", "after_json")]
        if has_before:
            steps.insert(1, ("backtest", "before", "before_json"))
        results: dict[str, Any] = {}
        for kind, side, field in steps:
            outcome = self._step(row, kind, side, bench.request)
            state, value, reason = outcome
            if state == "ok":
                results[field] = value
                continue
            if value is not None:
                results[field] = value
            self.store.move(row["id"], state, reason=reason, **results)
            return
        self.store.move(row["id"], "done", **results)

    def _defines_before(self, row: dict[str, Any]) -> bool:
        from vector_trading.services.alpha_eval.snapshot import alpha_names

        path = self.folder / "before" / row["file"]
        try:
            names = alpha_names(path.read_text("utf-8"))
        except OSError:
            return False
        return bool(names) and row["alpha"] in (names or [])

    def _step(
        self, row: dict[str, Any], kind: str, side: str, request: dict[str, Any]
    ) -> tuple[str, Any, str | None]:
        """Run one step; ``("ok", result, None)`` or ``(state, error or None, reason)``."""
        remaining = self.deadline - self.monotonic()
        if remaining <= 0:
            return "timeout", None, TURN_LIMIT
        ceiling = limits.CHECK_SECONDS if kind == "check" else limits.BACKTEST_SECONDS
        seconds = max(1, min(ceiling, int(remaining)))
        label = "check" if kind == "check" else side
        home = self.folder / f"{row['id']}-{label}"
        shutil.rmtree(home, ignore_errors=True)
        (home / "alphas").mkdir(parents=True, mode=0o700)
        source = self.folder / side / row["file"]
        try:
            shutil.copyfile(source, home / "alphas" / row["file"])
        except OSError:
            return "failed", None, f"the {side} text of {row['file']} is missing"
        body = {
            "kind": kind,
            "request": request,
            "seconds": ceiling,
            "data_limit_mib": limits.DATA_LIMIT_MIB,
        }
        atomic_write(home / limits.STEP_FILE, json.dumps(body, sort_keys=True).encode())
        options: dict[str, Any] = {
            "cwd": str(home),
            "env": step_env(self.settings, home),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if os.name == "posix":
            options["start_new_session"] = True
        else:
            options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            proc = self.spawn([*vth_argv(), "alphas", "eval-step", "--json"], **options)
        except OSError as exc:
            return "failed", None, f"could not start the step: {exc}"
        try:
            proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            terminate_process_tree(proc)
            _kill_group(proc)
            reason = TURN_LIMIT if seconds < ceiling else f"{label} time limit ({ceiling} s)"
            return "timeout", None, reason
        code = proc.returncode
        _kill_group(proc)
        return self._read_result(home, code)

    def _read_result(self, home: Path, code: int | None) -> tuple[str, Any, str | None]:
        path = home / limits.RESULT_FILE
        try:
            size = path.stat().st_size
        except OSError:
            return "failed", None, _exit_reason(code)
        if size > limits.RESULT_LIMIT_BYTES:
            return "failed", None, "the step result is over 1 MiB"
        try:
            doc = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return "failed", None, "the step result is not JSON"
        if not isinstance(doc, dict):
            return "failed", None, "the step result is not an object"
        error = doc.get("error")
        if isinstance(error, dict):
            shown = {
                "code": str(error.get("code"))[:100],
                "message": str(error.get("message"))[: limits.MESSAGE_LIMIT],
            }
            return "failed", shown, f"{shown['code']}: {shown['message']}"[:500]
        result = doc.get("result")
        if not isinstance(result, dict):
            return "failed", None, "the step result has no result"
        return "ok", result, None


def _lock(home: Path, sleep: Callable[[float], None], monotonic: Callable[[], float]) -> Any:
    lock = FileLock(evals_dir(home) / "locks" / "run.lock")
    give_up = monotonic() + limits.LOCK_WAIT_SECONDS
    while not lock.try_acquire():
        if monotonic() >= give_up:
            return None
        sleep(1.0)
    return lock


def _sweep(home: Path, store: EvalStore, keep: str) -> None:
    """Delete the folder of every other turn that has no ``queued`` or ``running`` record."""
    root = evals_dir(home)
    if not root.is_dir():
        return
    open_turns = store.open_turns()
    for child in root.iterdir():
        if child.name == keep or not _TURN_RE.match(child.name) or child.name in open_turns:
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)


def run_turn(
    settings: Any,
    turn_id: str,
    *,
    spawn: Spawn = subprocess.Popen,
    clock: Callable[[], datetime] = utc_now,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Evaluate every ``queued`` record of ``turn_id``; return the count of records per state.
    An unknown or finished turn gives ``{turn_id, records: 0}``."""
    if not _TURN_RE.match(turn_id):
        return {"turn_id": turn_id, "records": 0}
    home = Path(settings.home)
    store = EvalStore(get_db_path(home), clock)
    if not any(r["state"] == "queued" for r in store.turn_rows(turn_id)):
        return {"turn_id": turn_id, "records": 0}
    folder = turn_dir(home, turn_id)
    lock = _lock(home, sleep, monotonic)
    try:
        if lock is None:
            for row in store.turn_rows(turn_id):
                if row["state"] == "queued":
                    store.move(row["id"], "failed", reason=LOCK_HELD)
            return _counts(store, turn_id)
        store.mark_stale()
        _sweep(home, store, keep=turn_id)
        sup = _Supervisor(settings, turn_id, spawn, clock, monotonic)
        for row in store.turn_rows(turn_id):
            if row["state"] != "queued":
                continue
            try:
                sup.run_record(row)
            except Exception as exc:  # one record's failure never stops the others
                with contextlib.suppress(Exception):
                    store.move(row["id"], "failed", reason=f"supervisor error: {exc}"[:500])
        return _counts(store, turn_id)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        if lock is not None:
            lock.release()


def _counts(store: EvalStore, turn_id: str) -> dict[str, Any]:
    states: dict[str, int] = {}
    rows = store.turn_rows(turn_id)
    for row in rows:
        states[row["state"]] = states.get(row["state"], 0) + 1
    return {"turn_id": turn_id, "records": len(rows), "states": states}
