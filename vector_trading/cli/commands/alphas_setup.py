"""``alphas setup NAME`` (Spec 28 section 4.2): the run setup of an alpha, read from its source
without running it, and, with ``--run``, the run of its matrix (``services/alpha_setup*.py``).

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

import math
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

__all__ = ["add"]

SCHEMA = "vt.alphas.setup.v1"
MODES = ("one", "grid")


def _grid(items: list[str] | None) -> dict[str, tuple[float, float]] | None:
    """``name=from..to`` options as a dict; ``None`` when none is given."""
    if not items:
        return None
    out: dict[str, tuple[float, float]] = {}
    for item in items:
        name, sep, span = item.partition("=")
        low, dots, high = span.partition("..")
        if not sep or not dots or not name:
            raise ConfigError(f"--grid takes name=from..to, got {item!r}.")
        try:
            bounds = (float(low), float(high))
        except ValueError:
            bounds = (math.nan, math.nan)
        if not all(math.isfinite(v) for v in bounds):
            raise ConfigError(f"--grid {item!r}: from and to must be finite numbers.")
        out[name.strip()] = bounds
    return out


def _values(items: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items or []:
        name, sep, raw = item.partition("=")
        if not sep or not name:
            raise ConfigError(f"--param takes name=value, got {item!r}.")
        out[name.strip()] = raw
    return out


def _bounds(param: dict[str, Any]) -> str:
    if param["min"] is None:
        return "-"
    step = f", step {param['step']:g}" if param["step"] is not None else ""
    return f"{param['min']:g} to {param['max']:g}{step}"


def _spec_text(data: dict[str, Any]) -> str:
    spec, plan = data["spec"], data["plan"]
    time = spec["time"]
    head = render.record(
        [
            ("alpha", spec["name"]),
            ("declared", "yes" if spec["declared"] else "no (parameters and data only)"),
            ("data", ", ".join(d["name"] for d in spec["datasets"]) or "none"),
            ("period", f"{time['start']} to {time['end']} ({time['bar']} bars)"),
            ("warmup", f"{time['warmup_bars']} bars"),
            ("profiles", ", ".join(data["setup"]["profiles"]) or "none"),
            ("symbols", ", ".join(data["setup"]["symbols"])),
            ("trials", f"{plan['trials']} in {plan['cells']} cells ({plan['mode']})"),
        ]
    )
    params = render.table(
        [
            {
                "name": p["name"],
                "kind": p["kind"],
                "value": data["setup"]["values"][p["name"]],
                "bounds": _bounds(p),
            }
            for p in spec["params"]
        ],
        [
            ("name", "Param", "l"),
            ("kind", "Kind", "l"),
            ("value", "Value", "r"),
            ("bounds", "Bounds", "l"),
        ],
    )
    lines = [f"{chk['severity']}: {chk['text']}" for chk in data["checks"]]
    return render.join(head, params, "\n".join(["Checks", *lines]) if lines else "")


def _run_text(data: dict[str, Any]) -> str:
    rows = [
        {
            "cell": cell["key"],
            "status": cell["status"],
            "sharpe": cell.get("sharpe"),
            "trials": cell.get("trials", 0),
            "best": cell.get("best") or cell.get("reason") or "",
        }
        for cell in data["cells"]
    ]
    table = render.table(
        rows,
        [
            ("cell", "Cell", "l"),
            ("status", "Status", "l"),
            ("sharpe", "Sharpe", "r"),
            ("trials", "Trials", "r"),
            ("best", "Best", "l"),
        ],
    )
    return render.join(table, f"{data['trials']} trials, {len(data['runs'])} runs stored")


def add(alphas_app: typer.Typer) -> None:
    @cmd(alphas_app, "setup", SCHEMA, group="alphas", stream=True)
    def alphas_setup(
        env: Env,
        name: Annotated[str, typer.Argument(help="The alpha.")],
        dataset: c.Dataset = None,
        param: c.Param = None,
        grid: Annotated[
            list[str] | None,
            typer.Option("--grid", help="A parameter's grid, name=from..to (repeat)."),
        ] = None,
        profile: Annotated[
            list[str] | None, typer.Option("--profile", "-p", help="A profile (repeat).")
        ] = None,
        symbol: Annotated[
            list[str] | None, typer.Option("--symbol", help="A symbol of the matrix (repeat).")
        ] = None,
        start: c.From = None,
        end: c.To = None,
        mode: Annotated[str, typer.Option("--mode", help="one (the values) or grid.")] = "one",
        run: Annotated[bool, typer.Option("--run", help="Run the matrix.")] = False,
        confirm: Annotated[
            bool, typer.Option("--confirm", help="Start a run above 200 trials.")
        ] = False,
    ) -> Result:
        """The run setup the alpha declares (read without running it); --run runs its matrix."""
        from vector_trading.services import alpha_setup, alpha_setup_checks, alpha_setup_run

        if mode not in MODES:
            raise ConfigError("--mode must be one or grid.")
        spec = alpha_setup.resolve(env.settings, name, dataset)
        setup = alpha_setup.setup_of(
            spec,
            values=_values(param),
            grid=_grid(grid),
            start=start,
            end=end,
            profiles=profile,
            symbols=symbol,
        )
        plan = alpha_setup.plan(spec, setup, mode)
        checks = alpha_setup_checks.checks(spec, setup, mode)
        data: dict[str, Any] = {
            "declared": spec["declared"],
            "spec": spec,
            "setup": setup,
            "plan": plan,
            "plans": {m: alpha_setup.plan(spec, setup, m) for m in MODES},
            "checks": checks,
        }
        if not run:
            return Result(SCHEMA, data, lambda: _spec_text(data))

        def emit(payload: dict[str, Any]) -> None:
            event = dict(payload)
            env.event(event.pop("event"), **event)

        def progress(stage: str, percent: float, label: str) -> None:
            env.progress(stage, percent, label)

        data["run"] = alpha_setup_run.run(
            env.settings,
            env.store,
            spec,
            setup,
            mode,
            confirm=confirm,
            emit=emit,
            progress=progress,
            cancel=env.cancel,
        )
        return Result(SCHEMA, data, lambda: _run_text(data["run"]))
