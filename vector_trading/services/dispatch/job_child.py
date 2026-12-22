"""The process that runs one dispatched job at a worker (DIST-04).

``python -m vector_trading.services.dispatch.job_child SPOOL`` reads ``SPOOL/job.json`` (the
checked argv and the limits), lowers its own memory limit, runs the command in this process against
the worker's home (``VT_HOME``) with the alpha files of the job (``VT_ALPHAS_DIR``), prints each
event as one JSON line, and writes ``SPOOL/result.json`` with the envelope and, for a stored run or
a downloaded dataset, the bundle ``SPOOL/result.tar`` with its SHA-256 and size. SIGTERM cancels the
command; the worker kills the process when it outlives its time.

A job of kind ``bots command`` runs no vth command: ``command_job`` starts its program instead.
"""

from __future__ import annotations

import json
import os
import signal
import sys
from pathlib import Path
from typing import Any

from vector_trading.services.dispatch.command_spec import COMMAND_KIND

NICE = 5


def limit_memory(mib: int, *, hard_too: bool = False) -> str | None:
    """Lower this process's data limit (Linux) to ``mib``; returns a problem or None. With
    ``hard_too`` a program this process starts cannot raise it again."""
    if not sys.platform.startswith("linux") or mib <= 0:
        return None
    import resource

    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
        wanted = mib * 1024 * 1024
        if hard != resource.RLIM_INFINITY:
            wanted = min(wanted, hard)
        resource.setrlimit(resource.RLIMIT_DATA, (wanted, wanted if hard_too else hard))
        os.nice(NICE)
    except (OSError, ValueError) as exc:
        return f"the memory limit could not be set: {exc}"
    return None


def _write_line(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, default=str) + "\n")
    sys.stdout.flush()


def _bundle(
    kind: str, envelope: dict[str, Any], argv: list[str], settings: Any, store: Any, out: Path
) -> bool:
    """Write the bundle of the job's result; False when the result has nothing to hand back."""
    from vector_trading.services import data_fingerprint, dataset_meta
    from vector_trading.services.dispatch import importer

    data = envelope.get("data") or {}
    if kind in ("backtest", "optimize"):
        run_id = data.get("run_id")
        if not isinstance(run_id, str) or data.get("saved") is False:
            return False
        importer.export_run(store, run_id, out)
        return True
    if kind == "alphas setup":  # the setup's matrix: 1 to N stored runs (UX11-27)
        run_ids = (data.get("run") or {}).get("runs") or []
        if not run_ids:
            return False
        importer.export_runs(store, [str(r) for r in run_ids], out)
        return True
    dataset_id = argv[argv.index("--id") + 1]
    path = data_fingerprint.dataset_file(settings, dataset_id)
    if path is None:
        return False
    importer.export_dataset(path, dataset_meta.sidecar_path(path), out)
    return True


def run(spool: Path) -> int:
    from vector_trading import _core
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command
    from vector_trading.services import data_fingerprint
    from vector_trading.services.settings import load_settings
    from vector_trading.services.store import Store

    job = json.loads((spool / "job.json").read_text(encoding="utf-8"))
    is_command = job["kind"] == COMMAND_KIND
    problem = limit_memory(int(job.get("memory_mib") or 0), hard_too=is_command)
    if problem is not None:
        envelope = runner.error_envelope({"code": "LIMITS", "message": problem, "details": {}})
        _finish(spool, envelope, None)
        return 1
    if is_command:
        return _run_command(spool, job)
    token = _core.CancelToken()
    signal.signal(signal.SIGTERM, lambda *_: token.cancel())
    settings = load_settings().ensure()
    store = Store(settings.db_path)
    try:
        envelope = _in_thread(
            lambda: runner.run_in_process(
                root_command(),
                list(job["argv"]),
                shared=runner.Shared(settings, store),
                emit=_write_line,
                cancel=token,
            )
        )
        bundle = None
        out = spool / "result.tar"
        if envelope.get("ok") and _bundle(job["kind"], envelope, job["argv"], settings, store, out):
            size = out.stat().st_size
            if size > int(job.get("max_bundle_bytes") or size):
                out.unlink()
                envelope = runner.error_envelope(
                    {
                        "code": "SPOOL_FULL",
                        "message": "the result is larger than the worker's spool takes",
                        "details": {},
                    }
                )
            else:
                bundle = {"sha256": data_fingerprint.content_sha256(out), "size": size}
    finally:
        store.close()
    _finish(spool, envelope, bundle)
    return 0 if envelope.get("ok") else 1


def _run_command(spool: Path, job: dict[str, Any]) -> int:
    """Run a bot's command; the job succeeded when its outcome could be handed back."""
    from vector_trading.services import data_fingerprint
    from vector_trading.services.dispatch import command_job

    out = spool / "result.tar"
    outcome = command_job.run(job["command"], spool / "work")
    command_job.export(job["command"], outcome, out)
    data = {
        "bot_id": job["command"]["bot_id"],
        "command_id": job["command"]["command_id"],
        "schedule_run_id": job["command"]["run_id"],
        "status": outcome["status"],
        "exit_code": outcome["exit_code"],
        "duration_ms": outcome["duration_ms"],
    }
    bundle = {"sha256": data_fingerprint.content_sha256(out), "size": out.stat().st_size}
    _finish(spool, {"ok": True, "schema": "vt.bots.command.v1", "data": data}, bundle)
    return 0


def _in_thread(work: Any) -> dict[str, Any]:
    """Run ``work`` in a thread, so this main thread stays free to take SIGTERM at once."""
    import threading

    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["envelope"] = work()
        except BaseException as exc:  # re-raised in the main thread
            box["error"] = exc

    thread = threading.Thread(target=run, name="vt-job", daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(0.2)
    if "error" in box:
        raise box["error"]
    envelope: dict[str, Any] = box["envelope"]
    return envelope


def _finish(spool: Path, envelope: dict[str, Any], bundle: dict[str, Any] | None) -> None:
    from vector_trading.cli import runner

    text = runner.dumps({"envelope": envelope, "bundle": bundle})
    temp = spool / "result.json.tmp"
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, spool / "result.json")


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1])))
