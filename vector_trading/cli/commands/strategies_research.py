"""``strategies returns``, ``methods`` and ``method-check``: the research side of the builder.

``returns`` is the Returns view, research only (no profile, never assignable), with ``--method``
also the candidates combined under weights fitted walk-forward; ``methods`` the
three built-in combine methods with their parameters; ``method-check`` reads a method written as
code and lists its problems without running any of it. All three only read.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd


def _names(values: list[str]) -> list[str]:
    """``--candidates`` given repeated or comma-separated, blanks dropped."""
    return [part.strip() for value in values for part in value.split(",") if part.strip()]


def _weights_line(members: list[dict[str, Any]]) -> str:
    return ", ".join(f"{m['candidate']} {render.pct(m['weight'], signed=False)}" for m in members)


def _combined_text(combined: dict[str, Any]) -> str:
    limits, walk = combined["weights"], combined["walk_forward"]
    names = {"out_of_sample": "Out of sample", "in_sample": "In sample", "equal_weight": "Equal"}
    blocks = []
    for key, name in names.items():
        block = combined["metrics"][key]
        sharpe = block["sharpe_ratio"]
        blocks.append(
            {
                "block": name,
                "total": render.pct(block["total_return"]),
                "sharpe": "-" if sharpe is None else f"{sharpe:.2f}",
                "vol": render.pct(block["annual_volatility"], signed=False),
                "mdd": render.pct(block["max_drawdown"]),
            }
        )
    folds = [
        {
            "fold": fold["fold"],
            "test": f"{fold['test']['start']} to {fold['test']['end']}",
            "method": fold["method_used"],
            "weights": _weights_line(fold["members"]),
            "dropped": ", ".join(d["candidate"] for d in fold["dropped"]) or "-",
        }
        for fold in combined["folds"]
    ]
    return render.join(
        render.record(
            [
                ("combined by", combined["method"]),
                (
                    "limits",
                    f"cap {limits['cap']:g}, floor {limits['floor']:g}, "
                    f"largest change {limits['max_change']:g}",
                ),
                (
                    "walk-forward",
                    f"{walk['mode']}, {walk['window_days']} days fitted, "
                    f"{walk['step_days']} days tested",
                ),
                ("next weights", _weights_line(combined["next"]["members"])),
            ]
        ),
        render.table(
            blocks,
            [
                ("block", "Block", "l"),
                ("total", "Total", "r"),
                ("sharpe", "Sharpe", "r"),
                ("vol", "Vol/year", "r"),
                ("mdd", "MDD", "r"),
            ],
        ),
        render.table(
            folds,
            [
                ("fold", "Fold", "r"),
                ("test", "Tested on", "l"),
                ("method", "Method", "l"),
                ("weights", "Weights", "l"),
                ("dropped", "Dropped", "l"),
            ],
        ),
        "Net of the fees and slippage of each candidate's own backtest.",
    )


def _returns_text(document: dict[str, Any]) -> str:
    period = document["period"]
    rows = [
        {
            "candidate": m["candidate"],
            "run": m["run"],
            "days": m["days"],
            "mean": render.pct(m["mean"], signed=True) if m["mean"] is not None else "-",
            "vol": render.pct(m["vol"], signed=False) if m["vol"] is not None else "-",
            "total": render.pct(m["total_return"], signed=True)
            if m["total_return"] is not None
            else "-",
        }
        for m in document["candidates"]
    ]
    return render.join(
        render.record(
            [
                ("returns view", document["id"]),
                ("target", document["target"]),
                ("dataset", document["dataset"]),
                ("timezone", document["timezone"]),
                ("shared days", f"{period['start']} to {period['end']} ({period['days']} days)"),
                ("research only", "yes: no profile, cannot run on an account"),
            ]
        ),
        render.table(
            rows,
            [
                ("candidate", "Candidate", "l"),
                ("run", "Run", "l"),
                ("days", "Days", "r"),
                ("mean", "Mean/day", "r"),
                ("vol", "Vol/day", "r"),
                ("total", "Shared total", "r"),
            ],
        ),
        *([_combined_text(document["combined"])] if document["combined"] else []),
        "\n".join(document["notes"]),
    )


def _methods_text(document: dict[str, Any]) -> str:
    methods = render.table(
        document["items"], [("id", "Method", "l"), ("name", "Name", "l"), ("summary", "", "l")]
    )
    first = document["items"][0]["params"]
    params = render.table(
        [
            {
                "name": p["name"],
                "default": p["default"],
                "range": f"{'above' if p['minExclusive'] else 'from'} {p['min']} to {p['max']}",
                "help": p["help"],
            }
            for p in first
        ],
        [("name", "Parameter", "l"), ("default", "Default", "r"), ("range", "Range", "l"),
         ("help", "", "l")],
    )  # fmt: skip
    return render.join(methods, "Parameters of every method\n" + params)


def _check_text(document: dict[str, Any]) -> str:
    if not document["problems"]:
        return f"No problems found. Hash {document['hash']}. Not run: check only."
    table = render.table(
        document["problems"],
        [
            ("line", "Line", "r"),
            ("column", "Col", "r"),
            ("severity", "Severity", "l"),
            ("code", "Code", "l"),
            ("message", "Message", "l"),
        ],
    )
    return render.join(table, "Not run: check only.")


def add(strategies_app: typer.Typer) -> None:
    @cmd(strategies_app, "returns", "vt.strategies.returns.v1", group="strategies")
    def strategies_returns(
        env: Env,
        target: Annotated[str, typer.Option("--target", help="The one symbol, e.g. BTCUSDT.")],
        candidates: Annotated[
            list[str],
            typer.Option("--candidates", help="Alphas or backtest run ids (repeat or a,b,c)."),
        ],
        min_days: Annotated[
            int, typer.Option("--min-days", help="The fewest shared days (20 to 2520).")
        ] = 120,
        method: Annotated[
            str | None,
            typer.Option(
                "--method",
                help="Combine them: equal, inverse_vol or risk_parity (none without it).",
            ),
        ] = None,
        cap: Annotated[
            float | None, typer.Option("--cap", help="The most one weight may be (0.2).")
        ] = None,
        floor: Annotated[
            float | None, typer.Option("--floor", help="The least a kept weight is (0.01).")
        ] = None,
        max_change: Annotated[
            float | None,
            typer.Option("--max-change", help="The most a weight moves between two folds (0.1)."),
        ] = None,
    ) -> Result:
        """The Returns view: the daily returns of alphas trading one symbol. Research only."""
        from vector_trading.services.strategies import returns_view
        from vector_trading.services.strategies.request import METHODS

        limits = {"cap": cap, "floor": floor, "max_change": max_change}
        if method is None and any(value is not None for value in limits.values()):
            raise typer.BadParameter("--cap, --floor and --max-change need --method")
        if method is not None and method not in METHODS:
            raise typer.BadParameter(f"--method is {', '.join(METHODS)}")
        document = returns_view.build(
            env.settings, env.store, target, _names(candidates), min_days, method, limits
        )
        return Result("vt.strategies.returns.v1", document, _returns_text(document))

    @cmd(strategies_app, "methods", "vt.strategies.methods.v1", group="strategies")
    def strategies_methods(env: Env) -> Result:
        """The built-in combine methods and their parameters."""
        from vector_trading.services.strategies import methods

        document = methods.listing()
        return Result("vt.strategies.methods.v1", document, _methods_text(document))

    @cmd(strategies_app, "method-check", "vt.strategies.method_check.v1", group="strategies")
    def strategies_method_check(
        env: Env, file: Annotated[str, typer.Argument(help="Method file, or - for stdin.")]
    ) -> Result:
        """Check a combine method written as code. It is never run: check only."""
        from vector_trading.services.strategies import method_check

        source = c.local_file_text(env, file, "strategies method-check")
        document = method_check.check(source)
        result = Result("vt.strategies.method_check.v1", document, _check_text(document))
        result.exit_code = 0 if document["ok"] else 1
        return result
