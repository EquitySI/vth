"""``jobs`` commands: the job registry of the main (Spec 28 section 3.1)."""

import sys
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

jobs_app = typer.Typer(
    help="The jobs of the gateway: list, show, cancel and retry.", no_args_is_help=True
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
    health = job.get("health")
    return f"{job['state']} ({health})" if health and health != "ok" else str(job["state"])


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
        ("Result", job["result_ref"] or "-"),
    ]
    if error:
        pairs.append(("Error", f"{error.get('code')}: {error.get('message') or ''}".rstrip(": ")))
    return render.record(pairs)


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
    ) -> Result:
        """List the jobs, newest first."""
        from vector_trading.services.job_registry import public

        if not 1 <= limit <= 500:
            raise ConfigError("--limit must be between 1 and 500")
        items = [public(j) for j in _registry(env).list_jobs(state, command, limit)]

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
    ) -> Result:
        """Show one job: state, placement, heartbeat, attempts and result reference."""
        from vector_trading.services.job_registry import kept_result, public

        job = _job(env, job_id)
        data = public(job)
        if result:
            data["envelope"] = kept_result(job)
        return Result("vt.jobs.show.v1", data, lambda: _record(job))

    @cmd(jobs_app, "cancel", "vt.jobs.cancel.v1", group="jobs")
    def cancel_cmd(
        env: Env, job_id: Annotated[str, typer.Argument(help="The job id (jb_...).")]
    ) -> Result:
        """Ask a running job to stop; a job whose process is gone is marked lost."""
        job = _job(env, job_id)
        data = _registry(env).request_cancel(job["id"])
        if data["cancel_requested"]:
            text = f"Asked {job_id} to stop."
        else:
            text = f"{job_id} already ended: {data['state']}."
        return Result("vt.jobs.cancel.v1", data, text)

    @cmd(jobs_app, "retry", "vt.jobs.retry.v1", group="jobs", stream=True)
    def retry_cmd(
        env: Env, job_id: Annotated[str, typer.Argument(help="The job id (jb_...).")]
    ) -> Result:
        """Run a failed, cancelled or lost compute job again, as a new job."""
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
        new_id, _ = registry.open(
            command=job["command"],
            argv=argv,
            stdin=stdin,
            kind=job["kind"],
            caller="local",
            retry_of=job["id"],
            attempts=int(job["attempts"]) + 1,
        )
        envelope = _run_again(env, registry, new_id, argv, stdin)
        data = {
            "job": public(registry.get(new_id) or {}),
            "retry_of": job["id"],
            "result": envelope,
        }
        ok = bool(envelope.get("ok"))
        text = f"Retried {job_id} as {new_id}: {'succeeded' if ok else 'failed'}."
        return Result("vt.jobs.retry.v1", data, text, exit_code=0 if ok else runner.EXIT_USER)


def _run_again(
    env: Env, registry: Any, job_id: str, argv: list[str], stdin: str | None
) -> dict[str, Any]:
    """Run ``argv`` in this process as job ``job_id`` and return its envelope."""
    from vector_trading.cli.main import root_command

    def forward(event: dict[str, Any]) -> None:
        if env.call.emit is not None:
            env.call.emit(event)
        elif env.mode == "ndjson":
            sys.stdout.write(runner.dumps(event) + "\n")
            sys.stdout.flush()

    shared = env.shared or runner.Shared(env.settings)
    token = env.cancel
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
        registry.finish(job_id, envelope)
