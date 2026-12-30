"""``alphas setup NAME`` (Spec 28 section 4.2): the run setup of an alpha, read from its source
without running it, and, with ``--run``, the run of its matrix (``services/alpha_setup*.py``).
``--lookahead`` checks the setup for look-ahead and runs nothing (``alpha_setup_lookahead``).
``--run --on NAME|auto|main`` sends the whole matrix as one job (``dispatch_on``, UX11-27) once
the setup passes its checks here.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

import math
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands.dispatch_on import On, run_on
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError
from vector_trading.intervals import seconds as bar_seconds

__all__ = ["add"]

SCHEMA = "vt.alphas.setup.v1"
MODES = ("one", "grid")
#: The value of ``--grid`` and ``--profile`` that sends an empty grid or no profile.
NONE = "none"


def _none(option: str, items: list[str] | None) -> bool:
    """Whether ``items`` is the one word ``none``; ``none`` beside another value is refused."""
    if not items or NONE not in items:
        return False
    if len(items) > 1:
        raise ConfigError(f"{option} none takes no other {option}.")
    return True


def _grid(items: list[str] | None) -> dict[str, tuple[float, float]] | None:
    """``name=from..to`` options as a dict; ``None`` when none is given, empty for ``none``."""
    if not items:
        return None
    if _none("--grid", items):
        return {}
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


def _legs(profiles: list[str] | None, leverages: list[str] | None) -> dict[str, dict[str, Any]]:
    """``--leg-profile LEG=ID`` and ``--leg-leverage LEG=X`` as leg id to what replaces."""
    out: dict[str, dict[str, Any]] = {}
    for option, key, items in (
        ("--leg-profile", "profile", profiles),
        ("--leg-leverage", "leverage", leverages),
    ):
        for item in items or []:
            leg, sep, raw = item.partition("=")
            word = "ID" if key == "profile" else "X"
            if not sep or not leg.strip() or not raw.strip():
                raise ConfigError(f"{option} takes LEG={word}, got {item!r}.")
            value: Any = raw.strip()
            if key == "leverage":
                try:
                    value = float(value)
                except ValueError:
                    value = math.nan
            out.setdefault(leg.strip(), {})[key] = value
    return out


def _bounds(param: dict[str, Any]) -> str:
    if param["min"] is None:
        return "-"
    step = f", step {param['step']:g}" if param["step"] is not None else ""
    return f"{param['min']:g} to {param['max']:g}{step}"


def _spec_text(data: dict[str, Any]) -> str:
    spec, plan, look = data["spec"], data["plan"], data["lookahead"]
    time = spec["time"]
    head = render.record(
        [
            ("alpha", spec["name"]),
            ("declared", "yes" if spec["declared"] else "no (parameters and data only)"),
            ("data", ", ".join(d["name"] for d in spec["datasets"]) or "none"),
            ("period", f"{data['setup']['start']} to {data['setup']['end']}"),
            ("bar", f"{data['setup']['bar']} (bars: {', '.join(time['bars'])})"),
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
    if look is not None and look["status"] != "refused":  # a refused one is a check
        lines.append(look["text"])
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
            typer.Option(
                "--grid", help="A parameter's grid, name=from..to (repeat); none: no grid."
            ),
        ] = None,
        profile: Annotated[
            list[str] | None,
            typer.Option("--profile", "-p", help="A profile (repeat); none: no profile."),
        ] = None,
        symbol: Annotated[
            list[str] | None, typer.Option("--symbol", help="A symbol of the matrix (repeat).")
        ] = None,
        start: c.From = None,
        end: c.To = None,
        bar: Annotated[
            str | None, typer.Option("--bar", help="The bar of the run, one of the spec's bars.")
        ] = None,
        leg_profile: Annotated[
            list[str] | None,
            typer.Option("--leg-profile", help="A leg's profile id, LEG=ID (repeat)."),
        ] = None,
        leg_leverage: Annotated[
            list[str] | None,
            typer.Option("--leg-leverage", help="A leg's leverage, LEG=X (repeat)."),
        ] = None,
        mode: Annotated[str, typer.Option("--mode", help="one (the values) or grid.")] = "one",
        run: Annotated[bool, typer.Option("--run", help="Run the matrix.")] = False,
        confirm: Annotated[
            bool, typer.Option("--confirm", help="Start a run above 200 trials.")
        ] = False,
        lookahead: Annotated[
            bool,
            typer.Option("--lookahead", help="Check the setup for look-ahead; not with --run."),
        ] = False,
        on: On = None,
    ) -> Result:
        """The run setup the alpha declares (read without running it); --run runs its matrix."""
        from vector_trading.services import alpha_setup, alpha_setup_checks, alpha_setup_run
        from vector_trading.services import alpha_setup_lookahead as setup_lookahead

        if mode not in MODES:
            raise ConfigError("--mode must be one or grid.")
        if lookahead and run:
            raise ConfigError("--lookahead only checks the setup: leave out --run.")
        if on is not None and not run:
            raise ConfigError("--on places the run of the matrix: give --run too.")
        given = dict(locals())
        if bar is not None:
            bar_seconds(bar)
        spec = alpha_setup.resolve(env.settings, name, dataset, bar)
        setup = alpha_setup.setup_of(
            spec,
            values=_values(param),
            grid=_grid(grid),
            start=start,
            end=end,
            profiles=[] if _none("--profile", profile) else profile,
            symbols=symbol,
            bar=bar,
            legs=_legs(leg_profile, leg_leverage),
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
            "lookahead": None,
        }
        if lookahead:
            data["lookahead"], row = setup_lookahead.run(
                env.settings, spec, setup, checks, cancel=env.cancel, progress=env.progress
            )
            data["checks"] = checks + ([row] if row else [])
        if not run:
            return Result(SCHEMA, data, lambda: _spec_text(data))
        if on is not None:
            alpha_setup_checks.refusal(spec, setup, mode, confirm)
            return run_on(env, "alphas setup", on, given, lambda d: _run_text(d["run"]))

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
