"""The jobs a worker runs for its main, and the spool that keeps their results (DIST-04).

Each job has a folder ``<home>/node/spool/<job id>/`` with ``state.json``, ``job.json``, the alpha
files it loads, ``result.json``, ``log.json`` (its last lines, UX11-03) and, for a stored run or a
downloaded dataset, ``result.tar``. A job
runs in a child process (``job_child``) with a data limit of :data:`JOB_MEMORY_MIB` and is killed
after :data:`JOB_SECONDS`; its events give the progress, and the worker's heartbeat of a job is the
last time it saw the process alive. The child gets the worker's environment less every ``VT_``
variable, so no key of this machine reaches it either.

The spool is bounded: a result stays until the main acknowledges it or :data:`KEEP_SECONDS` pass,
and a new job is refused while :data:`SPOOL_JOBS` results or :data:`SPOOL_BYTES` wait. A job
belongs to the paired main that submitted it; another device of the worker cannot see it.

The ``cell`` events of an alpha setup's matrix (UX11-27) are kept as each cell's last state, at
most :data:`MAX_CELLS` cells, and shown in the job's view with ``cell_seq``, the number of cell
events seen, so the main forwards each change once.

A ``bots command`` job (FINAL-09) is taken only by a worker started with ``--accept-commands``; its
files go to the job's private ``work`` folder and ``command_job`` runs its program.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services import job_log
from vector_trading.services.dispatch import command_job, command_spec, readiness
from vector_trading.services.job_registry import JOB_ID_RE

JOB_SECONDS = 6 * 3600
JOB_MEMORY_MIB = 4096
SPOOL_BYTES = 4 << 30
SPOOL_JOBS = 32
KEEP_SECONDS = 7 * 86400
MAX_RUNNING = 1
GRACE_SECONDS = 10.0
TERMINAL = frozenset({"succeeded", "failed", "cancelled", "lost"})
#: The most cells of a setup's matrix a job's view keeps (``alpha_setup.HARD_CAP``).
MAX_CELLS = 5000


class NodeRefused(ConfigError):  # type: ignore[misc]
    """A job the worker does not take now; ``kind`` names why."""

    def __init__(self, kind: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class NodeJobs:
    """The jobs of one worker home."""

    def __init__(
        self,
        home: Path,
        *,
        seconds: float = JOB_SECONDS,
        memory_mib: int = JOB_MEMORY_MIB,
        spool_bytes: int = SPOOL_BYTES,
        spool_jobs: int = SPOOL_JOBS,
        python: str = sys.executable,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.home = home
        self.folder = home / "node" / "spool"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.seconds = seconds
        self.memory_mib = memory_mib
        self.spool_bytes = spool_bytes
        self.spool_jobs = spool_jobs
        self.python = python
        self.clock = clock
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._procs: dict[str, subprocess.Popen[str]] = {}
        self._load()

    # -- the spool --------------------------------------------------------------------------------

    def _dir(self, job_id: str) -> Path:
        if not JOB_ID_RE.fullmatch(job_id):
            raise NodeRefused("BAD_JOB", f"'{job_id}' is not a job id", 422)
        return self.folder / job_id

    def _save(self, job: dict[str, Any]) -> None:
        path = self.folder / job["job_id"] / "state.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(job, sort_keys=True), encoding="utf-8")
        os.replace(temp, path)

    def _load(self) -> None:
        """Read the spool; a job that was running when the worker stopped is lost."""
        for path in sorted(self.folder.glob("jb_*/state.json")):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if job.get("state") not in TERMINAL:
                job.update(
                    state="lost",
                    finished=_stamp(self.clock()),
                    error={"code": "LOST", "message": "the worker stopped while the job ran"},
                )
                self._save(job)
            self._jobs[str(job["job_id"])] = job

    def used_bytes(self) -> int:
        total = 0
        for path in self.folder.glob("jb_*/result.tar"):
            try:
                total += path.stat().st_size
            except OSError:
                continue
        return total

    def prune(self) -> int:
        """Remove the results older than :data:`KEEP_SECONDS`; returns how many."""
        now = self.clock()
        removed = 0
        with self._lock:
            for job_id, job in list(self._jobs.items()):
                if job["state"] in TERMINAL and now - float(job.get("ended_at") or now) > (
                    KEEP_SECONDS
                ):
                    shutil.rmtree(self.folder / job_id, ignore_errors=True)
                    del self._jobs[job_id]
                    removed += 1
        return removed

    # -- the main's calls -------------------------------------------------------------------------

    def _own(self, job_id: str, device_id: str) -> dict[str, Any]:
        self._dir(job_id)
        job = self._jobs.get(job_id)
        if job is None or job.get("device_id") != device_id:
            raise NodeRefused("JOB_NOT_FOUND", f"no job {job_id} here", 404)
        return job

    def submit(self, job_id: str, spec: dict[str, Any], device_id: str) -> dict[str, Any]:
        """Start a job; the same job id again returns the job as it is."""
        folder = self._dir(job_id)
        is_command = spec["kind"] == command_spec.COMMAND_KIND
        if is_command and not readiness.accepts_commands():
            raise NodeRefused(
                "COMMANDS_REFUSED",
                "this worker runs no bot commands: its owner did not start it with "
                "--accept-commands",
                403,
            )
        self.prune()
        with self._lock:
            known = self._jobs.get(job_id)
            if known is not None:
                if known.get("device_id") != device_id:
                    raise NodeRefused("JOB_EXISTS", f"job {job_id} belongs to another main")
                return self._view(known)
            running = [j for j in self._jobs.values() if j["state"] not in TERMINAL]
            if len(running) >= MAX_RUNNING:
                raise NodeRefused("BUSY", "the worker runs another job; try again when it ends")
            used = self.used_bytes()
            if len(self._jobs) >= self.spool_jobs or used >= self.spool_bytes:
                raise NodeRefused(
                    "SPOOL_FULL",
                    "results wait in the worker's spool for the main to take them; the worker "
                    "takes no new job until they are taken or expire",
                    507,
                )
            if folder.exists():  # left by a start that did not finish; not a known job
                shutil.rmtree(folder)
            folder.mkdir(parents=True)
            job_file = {
                "kind": spec["kind"],
                "memory_mib": self.memory_mib,
                "max_bundle_bytes": self.spool_bytes - used,
            }
            if is_command:
                folder.chmod(0o700)
                command_spec.write_files(spec, folder / "work")
                job_file["command"] = {k: v for k, v in spec.items() if k != "files"}
            else:
                alphas = folder / "alphas"
                alphas.mkdir()
                for name, text in spec["files"].items():
                    (alphas / name).write_text(text, encoding="utf-8")
                job_file["argv"] = spec["argv"]
            (folder / "job.json").write_text(json.dumps(job_file), encoding="utf-8")
            now = self.clock()
            job: dict[str, Any] = {
                "job_id": job_id,
                "device_id": device_id,
                "kind": spec["kind"],
                "state": "running",
                "created": _stamp(now),
                "started": _stamp(now),
                "finished": None,
                "heartbeat": _stamp(now),
                "progress": 0.0,
                "error": None,
                "bundle": None,
            }
            self._jobs[job_id] = job
            self._save(job)
            self._procs[job_id] = self._spawn(folder)
        threading.Thread(
            target=self._follow, args=(job_id,), name=f"vt-node-{job_id}", daemon=True
        ).start()
        return self._view(job)

    def _spawn(self, folder: Path) -> subprocess.Popen[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        env.update(VT_HOME=str(self.home), VT_ALPHAS_DIR=str(folder / "alphas"))
        with (folder / "stderr.log").open("w", encoding="utf-8") as errors:
            return subprocess.Popen(  # noqa: S603 - this Python and a fixed module
                [self.python, "-m", "vector_trading.services.dispatch.job_child", str(folder)],
                cwd=folder,
                env=env,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
            )

    def _follow(self, job_id: str) -> None:
        """Read the child's events until it ends; then record its result and its log."""
        proc = self._procs[job_id]
        timer = threading.Timer(self.seconds, self._stop, args=(job_id, "TIME_LIMIT"))
        timer.daemon = True
        timer.start()
        lines: list[dict[str, Any]] = []
        stage: str | None = None
        for line in proc.stdout or ():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            made = (
                job_log.event_line(event, _stamp(self.clock()), stage)
                if isinstance(event, dict)
                else None
            )
            if made is not None:
                lines = [*lines[-job_log.MAX_LINES :], made]
                stage = str(event.get("stage")) if event.get("event") == "progress" else stage
            if isinstance(event, dict) and event.get("event") == "cell":
                self._cell(job_id, event)
            if isinstance(event, dict) and event.get("event") == "progress":
                percent = event.get("percent")
                with self._lock:
                    job = self._jobs[job_id]
                    if isinstance(percent, int | float):
                        job["progress"] = max(float(job["progress"]), min(float(percent), 100.0))
                    job["heartbeat"] = _stamp(self.clock())
        code = proc.wait()
        timer.cancel()
        command_job.kill_left(self.folder / job_id)
        self._keep_log(job_id, lines, code)
        self._settle(job_id, code)

    def _cell(self, job_id: str, event: dict[str, Any]) -> None:
        """Keep the last state of one cell of a setup's matrix."""
        key, cell = event.get("key"), event.get("cell")
        if not isinstance(key, str) or not isinstance(cell, dict):
            return
        with self._lock:
            job = self._jobs[job_id]
            cells = job.setdefault("cells", {})
            if key not in cells and len(cells) >= MAX_CELLS:
                return
            cells[key] = cell
            job["cell_seq"] = int(job.get("cell_seq") or 0) + 1
            job["heartbeat"] = _stamp(self.clock())

    def _keep_log(self, job_id: str, lines: list[dict[str, Any]], code: int) -> None:
        """Write the job's last lines beside its result: its events, then what it wrote to
        stderr (as errors when it failed)."""
        folder = self.folder / job_id
        now = _stamp(self.clock())
        try:
            errors = (folder / "stderr.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            errors = ""
        tail = errors.splitlines()[-job_log.MAX_LINES :]
        lines = [*lines, *(job_log.line(t, now, error=code != 0) for t in tail if t.strip())]
        (folder / "log.json").write_text(json.dumps(job_log.tail(lines)), encoding="utf-8")

    def _log(self, job_id: str) -> list[dict[str, Any]]:
        try:
            kept = json.loads((self.folder / job_id / "log.json").read_text("utf-8"))
        except (OSError, ValueError):
            return []
        return job_log.tail(kept if isinstance(kept, list) else [])

    def _settle(self, job_id: str, code: int) -> None:
        folder = self.folder / job_id
        try:
            result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = None
        with self._lock:
            job = self._jobs[job_id]
            stopped = job.pop("stopping", None)
            if result is None:
                kind = stopped or "CRASHED"
                job["error"] = {
                    "code": kind,
                    "message": f"the job process ended with exit code {code}",
                }
                job["state"] = "cancelled" if kind == "CANCELLED" else "failed"
            else:
                envelope = result.get("envelope") or {}
                error = envelope.get("error") if not envelope.get("ok") else None
                job["bundle"] = result.get("bundle")
                job["error"] = (
                    {"code": str(error.get("code")), "message": str(error.get("message"))[:500]}
                    if isinstance(error, dict)
                    else None
                )
                if envelope.get("ok"):
                    job["state"], job["progress"] = "succeeded", 100.0
                elif job["error"] and job["error"]["code"] == "CANCELLED":
                    job["state"] = "cancelled"
                else:
                    job["state"] = "failed"
            if stopped in ("TIME_LIMIT", "LOST"):
                message = {
                    "TIME_LIMIT": f"the job ran past the worker's {int(self.seconds)} s",
                    "LOST": "the worker stopped while the job ran",
                }[stopped]
                job.update(state="failed" if stopped == "TIME_LIMIT" else "lost", bundle=None)
                job["error"] = {"code": stopped, "message": message}
            now = self.clock()
            job.update(finished=_stamp(now), heartbeat=_stamp(now), ended_at=now)
            self._procs.pop(job_id, None)
            self._save(job)

    def _stop(self, job_id: str, why: str) -> None:
        """Ask the child to stop (SIGTERM), and kill it after :data:`GRACE_SECONDS`."""
        with self._lock:
            proc = self._procs.get(job_id)
            if proc is None:
                return
            self._jobs[job_id]["stopping"] = why
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)

        def kill() -> None:
            if proc.poll() is None:
                proc.kill()

        killer = threading.Timer(GRACE_SECONDS, kill)
        killer.daemon = True
        killer.start()

    def cancel(self, job_id: str, device_id: str) -> dict[str, Any]:
        job = self._own(job_id, device_id)
        if job["state"] not in TERMINAL:
            self._stop(job_id, "CANCELLED")
        return self.view(job_id, device_id)

    def view(self, job_id: str, device_id: str) -> dict[str, Any]:
        with self._lock:
            return self._view(self._own(job_id, device_id))

    def _view(self, job: dict[str, Any]) -> dict[str, Any]:
        hidden = ("device_id", "ended_at", "stopping", "cells")
        view = {k: v for k, v in job.items() if k not in hidden}
        if job.get("cells"):
            view["cells"] = [{"key": k, "cell": c} for k, c in job["cells"].items()]
        proc = self._procs.get(job["job_id"])
        if proc is not None and proc.poll() is None:
            view["heartbeat"] = _stamp(self.clock())  # this worker sees the process alive now
        if job["state"] in TERMINAL:
            view["envelope"] = self._envelope(job["job_id"])
            view["log"] = self._log(job["job_id"])
        return view

    def _envelope(self, job_id: str) -> dict[str, Any] | None:
        try:
            result = json.loads((self.folder / job_id / "result.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None
        envelope = result.get("envelope")
        return envelope if isinstance(envelope, dict) else None

    def read_result(self, job_id: str, device_id: str, offset: int, limit: int) -> bytes:
        job = self._own(job_id, device_id)
        if job["state"] != "succeeded" or not job.get("bundle"):
            raise NodeRefused("NO_RESULT", f"job {job_id} has no result to take")
        path = self.folder / job_id / "result.tar"
        with path.open("rb") as handle:
            handle.seek(max(0, offset))
            return handle.read(max(0, min(limit, 8 << 20)))

    def acknowledge(self, job_id: str, device_id: str) -> dict[str, Any]:
        """The main took the result: remove the job's folder."""
        job = self._own(job_id, device_id)
        if job["state"] not in TERMINAL:
            raise NodeRefused("RUNNING", f"job {job_id} still runs")
        with self._lock:
            self._jobs.pop(job_id, None)
        shutil.rmtree(self.folder / job_id, ignore_errors=True)
        return {"job_id": job_id, "removed": True}

    def forget(self, device_id: str) -> int:
        """The main ``device_id`` unpaired from this worker: stop its running jobs and drop the
        results it will never take. Returns how many jobs it had here."""
        with self._lock:
            mine = [j for j in self._jobs.values() if j.get("device_id") == device_id]
            ended = [j["job_id"] for j in mine if j["state"] in TERMINAL]
            for job_id in ended:
                del self._jobs[job_id]
        for job in mine:
            if job["state"] not in TERMINAL:
                self._stop(job["job_id"], "REVOKED")
        for job_id in ended:
            shutil.rmtree(self.folder / job_id, ignore_errors=True)
        return len(mine)

    def shutdown(self) -> None:
        """Stop every running child (the worker is stopping)."""
        with self._lock:
            ids = list(self._procs)
        for job_id in ids:
            self._stop(job_id, "LOST")


__all__ = [
    "JOB_MEMORY_MIB",
    "JOB_SECONDS",
    "KEEP_SECONDS",
    "MAX_CELLS",
    "SPOOL_BYTES",
    "SPOOL_JOBS",
    "NodeJobs",
    "NodeRefused",
]
