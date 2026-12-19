"""``research summary``: the runs, alphas and strategies of a window of time (Spec 28
section 4.2)."""

from typing import Annotated, Any

import typer

from vector_trading.cli import metrics_line, render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands import runs_text
from vector_trading.cli.runner import Env, Result, cmd

research_app = typer.Typer(help="What the research did over a period.", no_args_is_help=True)


def _text(data: dict[str, Any]) -> str:
    runs = data["runs"]
    strategies = data["strategies"]
    head = render.record(
        [
            ("since", data["since"] or "-"),
            ("until", data["until"] or "-"),
            ("runs", f"{runs['in_window']} of {runs['total']}"),
            ("failed", runs["by_state"].get("failed", 0)),
            ("alphas_ran", data["alphas"]["ran"]),
            ("strategies", f"{strategies['created']} new, {strategies['versions']} versions"),
        ]
    )
    rows = [
        {
            "alpha": item["alpha"],
            "runs": item["runs"],
            "failed": item["failed"],
            "run": (item["latest"] or {}).get("id") or "-",
            "metrics": runs_text.line((item["latest"] or {}).get("metrics")),
        }
        for item in data["alphas"]["items"]
    ]
    table = render.table(
        rows,
        [
            ("alpha", "Alpha", "l"),
            ("runs", "Runs", "r"),
            ("failed", "Failed", "r"),
            ("run", "Latest backtest", "l"),
            ("metrics", "Metrics", "l"),
        ],
    )
    profiles = ", ".join(
        f"{p['id']} ({p['runs']} runs, {p['strategies']} strategies)" for p in data["profiles"]
    )
    return render.join(
        head,
        table if rows else "No alpha ran in this period.",
        f"Profiles in use: {profiles}" if profiles else "",
    )


def add(app: typer.Typer) -> None:
    app.add_typer(research_app, name="research")

    @cmd(research_app, "summary", "vt.research.summary.v1", group="research")
    def research_summary(
        env: Env,
        since: Annotated[
            str | None,
            typer.Option(help="From this UTC date or date and time (default: the first run)."),
        ] = None,
        until: Annotated[
            str | None,
            typer.Option(help="To this UTC date (the whole day) or date and time (default: now)."),
        ] = None,
    ) -> Result:
        """Counts of runs, alphas and strategies over a period, and each alpha's latest run."""
        from vector_trading.services import research_summary as service

        low = c.created_bound(since, "--since") if since is not None else None
        high = c.created_bound(until, "--until", end=True) if until is not None else None
        data = service.summary(env.settings, low, high)
        for item in data["alphas"]["items"]:
            if item["latest"] is not None:
                item["latest"]["metrics"] = metrics_line.fill(item["latest"]["metrics"])
        return Result("vt.research.summary.v1", data, lambda: _text(data))
