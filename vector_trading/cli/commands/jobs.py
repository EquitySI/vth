"""``jobs`` commands: the job registry of the main (Spec 28 section 3.1)."""

import sys
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

jobs_app = typer.Typer(
    help="The jobs of the gateway: list, show, cancel, retry, import and places.",
    no_args_is_help=True,
)

#: The states a person may retry from.
RETRY_FROM = ("failed", "cancelled", "lost")

__all__ = ["add"]


def _registry(env: Env) -> Any:
    """The gateway's own registry when the call came through it, else one on this home."""
    from vector_trading.services.job_registry import JobRegistry

    shared = env.shared
    if shared is not None and shared.extra.get("job_registry") is not None:
        return shared.extra["job_registry"]
    return JobRegistry(env.settings.data_dir)


def _job(env: Env, job_id: str) -> dict[str, Any]:
    from vector_trading.services.job_registry import check_job_id

    found: dict[str, Any] | None = _registry(env).get(check_job_id(job_id))
    if found is None:
        raise ConfigError(f"job '{job_id}' not found")
    return found


def _state(job: dict[str, Any]) -> str:
    facts = job.get("dispatch") or {}
    if facts.get("stop") == "stop_unknown" and job["state"] == "running":
        return "running (stop_unknown)"
    if facts.get("result_state") and job["state"] in ("running", "failed"):
        return f"{job['state']} ({facts['result_state']})"
    health = job.get("health")
    return f"{job['state']} ({health})" if health and health != "ok" else str(job["state"])


def _with_facts(env: Env, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each job with its ``dispatch`` block (what the main knows of a job placed on a worker),
    its starts and the hash and time of its imported result (``job_log``)."""
    from vector_trading.services import job_log
    from vector_trading.services.dispatch.facts import Facts, public

    placed = [j["id"] for j in jobs if j.get("worker_id")]
    found = Facts(env.settings.data_dir).many(placed) if placed else {}
    logged = job_log.JobLog(env.settings.data_dir).many(j["id"] for j in jobs) if jobs else {}
    return [
        {
            **j,
            **job_log.facts(j, logged.get(j["id"])),
            "dispatch": (found.get(j["id"]) or public(None)) if j.get("worker_id") else None,
        }
        for j in jobs
    ]


def _log(env: Env, job: dict[str, Any]) -> list[dict[str, Any]]:
    """The job's last lines: kept from its worker, or read from its event file on the main."""
    from vector_trading.services import job_log

    if job.get("worker_id"):
        return job_log.JobLog(env.settings.data_dir).log(job["id"])
    at = str(job.get("finished") or job.get("started") or job["created"])
    return job_log.events_log(_registry(env).event_path(job["id"]), at)


def _worker_id(env: Env, worker: str) -> str:
    """A worker's node id from its id or name; ``main`` stays ``main``."""
    from vector_trading.services.remote.nodes import node_store

    if worker == "main":
        return worker
    for node in node_store(env.settings.home).list_nodes():
        if worker in (node["id"], node["name"]) or worker.lower() == node["name"].lower():
            return str(node["id"])
    raise ConfigError(f"no worker '{worker}'; list them with: vth nodes list")


def _main(env: Env) -> Any:
    from vector_trading.services.dispatch import recovery

    return recovery.main_of(env.settings, env.store, _registry(env))


def _worker_job(job: dict[str, Any]) -> None:
    if job["worker_id"] is None:
        raise ConfigError(f"job {job['id']} ran on the main: there is no worker to ask about it")


def _record(job: dict[str, Any]) -> str:
    error = job.get("error") or {}
    pairs: list[tuple[str, Any]] = [
        ("Job", job["id"]),
        ("Command", job["command"]),
        ("State", _state(job)),
        ("Placement", job["placement"]),
        ("Caller", job["caller"]),
        ("Attempts", job["attempts"]),
        ("Retry of", job["retry_of"] or "-"),
        ("Created", job["created"]),
        ("Started", job["started"] or "-"),
        ("Finished", job["finished"] or "-"),
        ("Heartbeat", job["heartbeat"] or "-"),
        ("Starts", f"{job.get('starts', 0)} ({job.get('failed_starts', 0)} failed)"),
        ("Result", job["result_ref"] or "-"),
        ("Result hash", job.get("result_sha256") or "-"),
        ("Imported", job.get("imported_at") or "-"),
    ]
    if error:
        pairs.append(("Error", f"{error.get('code')}: {error.get('message') or ''}".rstrip(": ")))
    return render.record(pairs)


def _places_text(data: dict[str, Any]) -> str:
    needs, main = data["needs"], data["main"]
    pairs: list[tuple[str, Any]] = [
        ("Job", needs["kind"]),
        ("Main", f"{main['name']} ({main['id']})"),
        ("Datasets", ", ".join(d["id"] for d in needs["datasets"]) or "none"),
        ("Plugins", ", ".join(f"{p['name']} {p['version']}" for p in needs["plugins"]) or "none"),
    ]
    if needs["needs_login"]:
        return render.join(render.record(pairs), "It may need a login: it runs on the main only.")
    if not data["workers"]:
        return render.join(render.record(pairs), "No workers: it runs on the main.")
    rows = [
        {
            "name": w["name"],
            "id": w["id"],
            "state": w["state"],
            "fits": "not checked" if w["ok"] is None else "yes" if w["ok"] else "no",
            "send": ", ".join(w["send"]) or "-",
            "reason": "; ".join(w["reasons"]) or w["reason"] or "-",
        }
        for w in data["workers"]
    ]
    table = render.table(
        rows,
        [
            ("name", "Worker", "l"),
            ("id", "Node", "l"),
            ("state", "State", "l"),
            ("fits", "Can run it", "l"),
            ("send", "Main sends", "l"),
            ("reason", "Reason", "l"),
        ],
    )
    return render.join(render.record(pairs), table)


def add(app: typer.Typer) -> None:
    app.add_typer(jobs_app, name="jobs")

    @cmd(jobs_app, "list", "vt.jobs.list.v1", group="jobs")
    def list_cmd(
        env: Env,
        state: Annotated[str | None, typer.Option(help="Only jobs in this state.")] = None,
        command: Annotated[
            str | None, typer.Option(help="Only this command, e.g. backtest.")
        ] = None,
        limit: Annotated[int, typer.Option(help="At most this many, newest first (1..500).")] = 50,
        worker: Annotated[
            str | None,
            typer.Option(help="Only the jobs placed on this worker (node id or name), or main."),
        ] = None,
        kind: Annotated[
            str | None,
            typer.Option(help="Only this kind: backtest, optimize, data_download, alpha_check."),
        ] = None,
    ) -> Result:
        """List the jobs, newest first."""
        from vector_trading.services import job_log
        from vector_trading.services.job_registry import public

        if not 1 <= limit <= 500:
            raise ConfigError("--limit must be between 1 and 500")
        if kind is not None:
            wanted = job_log.kind_command(kind)
            if command is not None and command != wanted:
                raise ConfigError("--kind and --command name different commands")
            command = wanted
        target = _worker_id(env, worker) if worker is not None else None
        found = job_log.list_jobs(
            _registry(env), state=state, command=command, worker=target, limit=limit
        )
        items = _with_facts(env, [public(j) for j in found])

        def text() -> str:
            if not items:
                return "No jobs."
            rows = [
                {
                    "id": j["id"],
                    "command": j["command"],
                    "state": _state(j),
                    "caller": j["caller"],
                    "created": j["created"],
                    "finished": j["finished"] or "-",
                    "result": j["result_ref"] or "-",
                }
                for j in items
            ]
            return render.table(
                rows,
                [
                    ("id", "Job", "l"),
                    ("command", "Command", "l"),
                    ("state", "State", "l"),
                    ("caller", "Caller", "l"),
                    ("created", "Created", "l"),
                    ("finished", "Finished", "l"),
                    ("result", "Result", "l"),
                ],
            )

        return Result("vt.jobs.list.v1", {"items": items}, text)

    @cmd(jobs_app, "show", "vt.jobs.show.v1", group="jobs")
    def show_cmd(
        env: Env,
        job_id: Annotated[str, typer.Argument(help="The job id (jb_...).")],
        result: Annotated[bool, typer.Option("--result", help="Add the kept envelope.")] = False,
        log: Annotated[
            bool, typer.Option("--log", help="Add the job's last 200 lines (time, text, error).")
        ] = False,
    ) -> Result:
        """Show one job: state, placement, heartbeat, attempts, starts and its imported result."""
        from vector_trading.services.job_registry import kept_result, public

        job = _with_facts(env, [_job(env, job_id)])[0]
        data = public(job)
        if result:
            data["envelope"] = kept_result(job)
        lines = _log(env, job) if log else []
        if log:
            data["log"] = lines

        def text() -> str:
            if not log:
                return _record(job)
            shown = [f"{x['at']}  {'! ' if x['error'] else ''}{x['text']}" for x in lines]
            return render.join(_record(job), "\n".join(shown) if shown else "No log lines.")

        return Result("vt.jobs.show.v1", data, text)

    @cmd(jobs_app, "places", "vt.jobs.places.v1", group="jobs")
    def places_cmd(
        env: Env,
        kind: Annotated[str, typer.Argument(help="The job to start: setup, optimize or download.")],
        alpha: Annotated[
            str | None, typer.Option("--alpha", help="The alpha of a setup or an optimization.")
        ] = None,
        dataset: Annotated[
            str | None,
            typer.Option(
                "--dataset", help="The dataset the start names; for a download, the one it writes."
            ),
        ] = None,
    ) -> Result:
        """What a job needs and which worker has it, asked now. Starts, sends and stores no job."""
        from vector_trading.services.dispatch.places import places

        data = places(env.settings, kind, alpha, dataset)
        return Result("vt.jobs.places.v1", data, lambda: _places_text(data))

    @cmd(jobs_app, "cancel", "vt.jobs.cancel.v1", group="jobs")
    def cancel_cmd(
        env: Env,
        job_id: Annotated[str, typer.Argument(help="The job id (jb_...).")],
        mark_lost: Annotated[
            bool,
            typer.Option(
                "--mark-lost",
                help="Stop waiting for a worker that did not confirm the stop: the job is lost.",
            ),
        ] = False,
    ) -> Result:
        """Ask a running job to stop; on a worker, say whether it confirmed (else stop_unknown)."""
        from vector_trading.services.dispatch import recovery

        job = _job(env, job_id)
        if mark_lost:
            _worker_job(job)
            data = recovery.mark_lost(_main(env), job["id"])
            return Result("vt.jobs.cancel.v1", data, f"Marked {job_id} lost.")
        if job["worker_id"] is not None:
            data = recovery.cancel(_main(env), job["id"])
        else:
            data = _registry(env).request_cancel(job["id"])
        if not data["cancel_requested"]:
            text = f"{job_id} already ended: {data['state']}."
        elif data.get("stop") == "stop_unknown":
            text = (
                f"Stop sent to {job_id}, not confirmed: its worker did not answer (stop_unknown)."
            )
        else:
            text = f"Asked {job_id} to stop."
        return Result("vt.jobs.cancel.v1", data, text)

    @cmd(jobs_app, "import", "vt.jobs.import.v1", group="jobs")
    def import_cmd(
        env: Env, job_id: Annotated[str, typer.Argument(help="The job id (jb_...).")]
    ) -> Result:
        """Ask a job's worker now: take the result it keeps, or settle the job on its answer."""
        from vector_trading.services.dispatch import recovery
        from vector_trading.services.job_registry import public

        job = _job(env, job_id)
        _worker_job(job)
        answer = recovery.check(_main(env), job["id"])
        shown = _with_facts(env, [_job(env, job_id)])[0]
        data = {**answer.public(), "job": public(shown)}
        ok = answer.answer not in ("import_failed", "failed")
        text = f"{job_id}: {answer.answer}: {answer.message}"
        return Result("vt.jobs.import.v1", data, text, exit_code=0 if ok else runner.EXIT_USER)

    @cmd(jobs_app, "retry", "vt.jobs.retry.v1", group="jobs", stream=True)
    def retry_cmd(
        env: Env,
        job_id: Annotated[str, typer.Argument(help="The job id (jb_...).")],
        on: Annotated[
            str | None,
            typer.Option(
                "--on",
                help="Place the new attempt: a worker's node id or name, auto or main.",
            ),
        ] = None,
    ) -> Result:
        """Run a failed, cancelled or lost compute job again, as a new job."""
        from vector_trading.services.dispatch import retry
        from vector_trading.services.job_registry import RETRYABLE, public

        registry = _registry(env)
        job = _job(env, job_id)
        if job["state"] not in RETRY_FROM:
            raise ConfigError(
                f"job {job_id} is {job['state']}; only a failed, cancelled or lost job is retried"
            )
        if job["command"] not in RETRYABLE:
            raise ConfigError(
                f"'{job['command']}' is not retried: only {', '.join(sorted(RETRYABLE))}, "
                "which change no account"
            )
        argv = job["argv"]
        stdin = job["_stdin"]
        if argv is None:
            raise ConfigError(
                f"job {job_id} came from a paired device, whose arguments are not kept"
            )
        if "-" in argv and stdin is None:
            raise ConfigError(f"the standard input of job {job_id} was too large to keep")
        run_argv = retry.argv_on(job, on)
        new_id, _ = registry.open(
            command=job["command"],
            argv=argv,
            stdin=stdin,
            kind=job["kind"],
            caller="local",
            retry_of=job["id"],
            attempts=int(job["attempts"]) + 1,
        )
        with retry.opened(new_id):
            envelope = _run_again(env, registry, new_id, run_argv, stdin, placed=on is not None)
        data = {
            "job": public(registry.get(new_id) or {}),
            "retry_of": job["id"],
            "result": envelope,
        }
        ok = bool(envelope.get("ok"))
        text = f"Retried {job_id} as {new_id}: {'succeeded' if ok else 'failed'}."
        return Result("vt.jobs.retry.v1", data, text, exit_code=0 if ok else runner.EXIT_USER)


def _run_again(
    env: Env, registry: Any, job_id: str, argv: list[str], stdin: str | None, placed: bool
) -> dict[str, Any]:
    """Run ``argv`` in this process as job ``job_id`` and return its envelope.

    ``placed``: the argv has ``--on``, whose dispatch starts and ends the row itself; a row it
    never reached (the placement refused) ends here."""
    from vector_trading.cli.main import root_command

    def forward(event: dict[str, Any]) -> None:
        if env.call.emit is not None:
            env.call.emit(event)
        elif env.mode == "ndjson":
            sys.stdout.write(runner.dumps(event) + "\n")
            sys.stdout.flush()

    shared = env.shared or runner.Shared(env.settings)
    token = env.cancel
    if not placed:
        registry.start(job_id, token)
    envelope: dict[str, Any] = runner.error_envelope(
        {"code": "INTERNAL", "message": "the command stopped without an answer", "details": {}}
    )
    try:
        envelope = runner.run_in_process(
            root_command(),
            argv,
            shared=shared,
            emit=forward,
            cancel=token,
            stdin=stdin if stdin is not None else "",
            gone=env.gone,
            actor=env.call.actor,
        )
        return envelope
    finally:
        if not placed or (registry.get(job_id) or {}).get("state") == "queued":
            registry.finish(job_id, envelope)
