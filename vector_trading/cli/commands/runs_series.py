"""``runs series``: a table of a run for charts and grids (Spec 28 section 4.2).

``--what returns`` is the run's daily returns: the engine's day bucketing of the stored equity
table in the profile time zone (``services/run_returns.py``), every day, never thinned.
``--what weights`` of a backtest is its stored run weights frame (``services/run_weights.py``);
of a fit it is the fit's own table, one row per fold and member.
"""

from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import runs_text
from vector_trading.cli.commands.runs import STRATEGY_KINDS, STRATEGY_TABLES, TABLES, _run
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import AlphaNotFoundError, ConfigError

#: The table of daily returns, read from the equity table.
RETURNS = "returns"


def _returns(env: Env, run: dict[str, Any], leg: str | None) -> Result:
    from vector_trading.services import run_returns

    if leg is not None:
        raise ConfigError("--what returns is of the whole book: leave out --leg.")
    data = run_returns.daily_returns(env.settings, env.store, run)
    text = render.join(
        render.record(
            [
                ("run", run["id"]),
                ("timezone", data["timezone"]),
                ("currency", data["currency"]),
                ("initial_cash", data["initial_cash"]),
                ("days", data["days"]),
            ]
        ),
        render.table(
            [
                {"date": d, "equity": e, "return": render.pct(r, signed=True)}
                for d, e, r in zip(data["date"], data["equity"], data["return"], strict=True)
            ],
            [("date", "Date", "l"), ("equity", "Equity", "r"), ("return", "Return", "r")],
        ),
    )
    return Result("vt.runs.series.v1", data, text)


def add(runs_app: typer.Typer) -> None:
    @cmd(runs_app, "series", "vt.runs.series.v1", group="runs")
    def runs_series(
        env: Env,
        run_id: str,
        what: Annotated[
            str, typer.Option(help="equity, returns, trades, positions, weights; of a fit more.")
        ] = "equity",
        max_points: Annotated[int, typer.Option(help="Thin curves to this many points.")] = 2000,
        symbol: Annotated[str | None, typer.Option(help="Only this symbol.")] = None,
        leg: Annotated[
            str | None, typer.Option("--leg", help="A leg of a book run: its own tables.")
        ] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Result:
        """A table of a run for charts and grids: equity (thinned), daily returns, trades
        (paged), positions, weights."""
        from vector_trading.services import run_weights
        from vector_trading.services.series import downsample

        run = _run(env, run_id)
        if what == RETURNS:
            return _returns(env, run, leg)
        fit = run["kind"] in STRATEGY_KINDS
        extra = STRATEGY_TABLES if fit else (run_weights.WEIGHTS,)
        if what not in (*TABLES, *extra):
            raise ConfigError(f"'what' must be {', '.join((*TABLES, RETURNS, *extra))}.")
        name = what
        if leg is not None:
            name = runs_text.leg_table(run, what, leg)
        table = env.store.get_series(run["id"], name)
        if table is None:
            raise AlphaNotFoundError(f"run '{run_id}' has no '{name}' table.")
        if what == "trades":
            n = len(next(iter(table.values()), []))
            rows = [i for i in range(n) if symbol is None or table["symbol"][i] == symbol]
            chosen = rows[(page - 1) * page_size : page * page_size]
            data: dict[str, Any] = {
                "total": len(rows),
                "page": page,
                "page_size": page_size,
                "columns": list(table),
                "rows": [[table[c][i] for c in table] for i in chosen],
            }
            text = render.table(
                [dict(zip(data["columns"], r, strict=True)) for r in data["rows"]],
                [(k, k, "l") for k in data["columns"]],
            )
            return Result("vt.runs.series.v1", data, text)
        if what == run_weights.WEIGHTS and not fit:
            weights = run_weights.select(table, symbol, max_points)
            n = len(next(iter(weights.values()), []))
            return Result("vt.runs.series.v1", weights, f"{n} points of {what}")
        if what == "positions" and symbol is not None:
            keep = [i for i, s in enumerate(table["symbol"]) if s == symbol]
            table = {k: [v[i] for i in keep] for k, v in table.items()}
        keys = [k for k in ("equity", "target_weight", "residual") if k in table]
        key = (keys or list(table)[1:] or list(table))[0]
        # The weights of a fit are one row per fold and member: there is nothing to thin.
        thinned = table if what == "weights" else downsample(table, key, max_points)
        n = len(next(iter(thinned.values()), []))
        return Result("vt.runs.series.v1", thinned, f"{n} points of {what}")
