"""``vth examples``: example alphas, data, runs and bots in one job (Spec 18 section 8)."""

# Typer reads the annotation objects: no ``from __future__ import annotations``.
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd

runner.ERROR_CODES["ExamplesBusy"] = ("EXAMPLES_BUSY", runner.EXIT_USER)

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


def add(app: typer.Typer) -> None:
    examples_app = typer.Typer(
        name="examples", help="Example alphas, data, runs and bots.", no_args_is_help=True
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
        """Say whether the examples were generated and whether a generate is running."""
        from vector_trading.services import examples as service

        data = service.status(_settings(env).home)
        return Result("vt.examples.status.v1", data, lambda: render.record(list(data.items())))
