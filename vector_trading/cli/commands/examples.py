"""``vth examples``: example alphas, data, runs and bots in one job (Spec 18 section 8)."""

# Typer reads the annotation objects: no ``from __future__ import annotations``.
import os
from collections.abc import Callable
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd

runner.ERROR_CODES["ExamplesBusy"] = ("EXAMPLES_BUSY", runner.EXIT_USER)

_Yes = Annotated[
    bool,
    typer.Option("--yes", help="Install the plugins the example needs without a question."),
]
_Force = Annotated[
    bool,
    typer.Option("--force", help="Run the steps again; the same inputs reuse the stored runs."),
]


def _settings(env: Env) -> Any:
    """The settings of this home; a home that cannot be made is a reason not to start."""
    from vector_trading.errors import ConfigError

    try:
        return env.settings
    except OSError as exc:
        raise ConfigError(
            f"Cannot create the examples: the home folder is not writable ({exc})."
        ) from exc


def _generate_text(data: dict[str, Any], home: Any) -> str:
    if data["already"]:
        head = "The examples were generated before; --force runs the steps again."
    else:
        head = f"{data['done']} of {len(data['steps'])} steps done."
    rows = [
        {
            "step": row["index"],
            "label": row["label"],
            "state": row["state"],
            "error": row["error"]["message"] if row["error"] else "",
        }
        for row in data["steps"]
    ]
    columns = [("step", "#", "r"), ("label", "Step", "l"), ("state", "State", "l")]
    if data["failed"]:
        columns.append(("error", "Error", "l"))
    table = render.table(rows, columns) if rows else ""
    return render.join(head, table, f"guide  {home / data['guide']}")


def _fund_text(data: dict[str, Any]) -> str:
    """The end of a setup or an undo: its steps, then what waits for the person."""
    steps = [
        {**row, "note": row["error"]["message"] if row["error"] else row["reason"] or ""}
        for row in data["steps"]
    ]
    table = render.table(
        steps,
        [
            ("index", "#", "r"),
            ("label", "Step", "l"),
            ("state", "State", "l"),
            ("note", "Note", "l"),
        ],
    )
    head = (
        f"{data['phase']}: {data['done']} of {data['total']} steps ended (job {data['job']['id']})."
    )
    waiting = [item for item in data["items"] if item["state"] in ("needs_secret", "needs_otp")]
    needs = [f"{item['id']}: {item['reason']}" for item in waiting]
    if needs:
        needs.append("vth examples list shows the command to type for each account.")
    return render.join(head, table, "\n".join(needs))


def _list_text(data: dict[str, Any]) -> str:
    """The manifest as tables: the agents, the schedules and the accounts."""
    agents = [{**row, "note": row["reason"] or ""} for row in data["agents"]]
    accounts = [
        {
            "key": row["key"],
            "credentials": ", ".join(
                f"{field['name']} {'set' if field['set'] else 'not set'}" for field in row["fields"]
            ),
            "command": row["command"],
        }
        for row in data["accounts"]
    ]
    return render.join(
        render.record(
            [
                ("departments", ", ".join(row["id"] for row in data["departments"])),
                ("alphas", ", ".join(data["alphas"])),
                ("datasets", ", ".join(data["datasets"])),
                ("strategy", data["strategy"]["name"]),
                ("runs", ", ".join(data["runs"])),
                ("guide", data["guide"]),
            ]
        ),
        render.table(
            agents,
            [
                ("id", "Agent", "l"),
                ("department", "Department", "l"),
                ("template", "Template", "l"),
                ("note", "Note", "l"),
            ],
        ),
        render.table(
            data["schedules"],
            [("id", "Schedule, paused", "l"), ("agent", "Agent", "l"), ("cron", "Cron, UTC", "l")],
        ),
        render.table(
            accounts,
            [
                ("key", "Account", "l"),
                ("credentials", "Credentials", "l"),
                ("command", "Command", "l"),
            ],
        ),
    )


def _run_fund(env: Env, name: str, run: Callable[..., dict[str, Any]]) -> Result:
    """Run a setup or an undo: each event is a ``step`` line and moves the progress bar."""

    def on_event(event: dict[str, Any]) -> None:
        env.event("step", schema="vt.examples.fund_step.v1", **event)
        step = event["step"]
        ended = step["index"] - (step["state"] == "running")
        env.progress("examples", 100.0 * ended / 15, step["label"])

    shared = env.shared
    data = run(
        _settings(env),
        env.store,
        env=os.environ,
        on_event=on_event,
        cancel=env.cancel,
        registry=shared.extra.get("job_registry") if shared is not None else None,
    )
    return Result(f"vt.examples.{name}.v1", data, lambda: _fund_text(data))


def add(app: typer.Typer) -> None:
    examples_app = typer.Typer(
        name="examples",
        help="Example alphas, data, runs and bots, and the example fund.",
        no_args_is_help=True,
    )
    app.add_typer(examples_app, name="examples")

    @cmd(examples_app, "generate", "vt.examples.generate.v1", group="examples", stream=True)
    def generate(env: Env, force: _Force = False) -> Result:
        """Create example alphas, data, runs, optimizations, a department and bots."""
        from vector_trading.services import examples as service

        settings = _settings(env)
        in_terminal = env.mode == "text" and env.call.emit is None

        def on_step(step: dict[str, Any]) -> None:
            if not in_terminal:
                env.event("step", **step)
            elif step["state"] == "running":
                percent = 100.0 * (step["index"] - 1) / step["total"]
                env.progress("examples", percent, step["label"])

        data = service.generate(
            settings, env.store, force=force, cancel=env.cancel, on_step=on_step
        )
        return Result("vt.examples.generate.v1", data, lambda: _generate_text(data, settings.home))

    @cmd(examples_app, "status", "vt.examples.status.v1", group="examples")
    def status(env: Env) -> Result:
        """Say whether the examples were generated and where the example fund is."""
        from vector_trading.services import examples as service
        from vector_trading.services import examples_state

        home = _settings(env).home
        generated = service.status(home)
        fund = examples_state.status(home)
        data = {**generated, "fund": fund}

        def text() -> str:
            job = fund["job"]
            rows = [
                *generated.items(),
                ("fund", fund["phase"]),
                ("fund_steps", f"{fund['done']} of {fund['total']}"),
                ("fund_job", job["id"] if job else None),
            ]
            return render.record(rows)

        return Result("vt.examples.status.v1", data, text)

    @cmd(examples_app, "list", "vt.examples.manifest.v1", group="examples")
    def list_cmd(env: Env) -> Result:
        """List what the example fund holds and which account credentials are set."""
        from vector_trading.services import examples_state

        data = examples_state.listing(_settings(env), os.environ)
        return Result("vt.examples.manifest.v1", data, lambda: _list_text(data))

    @cmd(examples_app, "setup", "vt.examples.setup.v1", group="examples", stream=True)
    def setup(env: Env, yes: _Yes = False) -> Result:
        """Set up the example fund: alphas, runs, a book, 12 agents, schedules, demo accounts. On
        your own terminal it first offers the plugins its accounts need and the chat harnesses."""
        from vector_trading.cli.commands import plugins_set
        from vector_trading.services import examples_fund

        _settings(env)
        plugins_set.for_examples(env, yes)

        return _run_fund(env, "setup", examples_fund.setup)

    @cmd(examples_app, "undo", "vt.examples.undo.v1", group="examples", stream=True)
    def undo(env: Env) -> Result:
        """Remove what the setup made and nobody changed since."""
        from vector_trading.services import examples_fund

        return _run_fund(env, "undo", examples_fund.undo)
