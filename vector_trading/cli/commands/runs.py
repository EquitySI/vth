"""``runs``: the stored backtests and optimizations (Spec 28 section 4.2)."""

import csv
import io
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd, dumps
from vector_trading.errors import AlphaNotFoundError, ConfigError

runs_app = typer.Typer(help="Stored runs.", no_args_is_help=True)


def _run(env: Env, run_id: str) -> dict[str, Any]:
    run = env.store.get_run(run_id)
    if run is None:
        raise AlphaNotFoundError(f"run '{run_id}' was not found. List them with: pbt runs list.")
    found: dict[str, Any] = run
    return found


def _rows_csv(table: dict[str, list[Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    columns = list(table)
    writer.writerow(columns)
    for i in range(len(next(iter(table.values()), []))):
        writer.writerow([table[k][i] for k in columns])
    return out.getvalue()


def add(app: typer.Typer) -> None:
    app.add_typer(runs_app, name="runs")

    @cmd(runs_app, "list", "vt.runs.list.v1", group="runs")
    def runs_list(
        env: Env,
        alpha: Annotated[str | None, typer.Option("--alpha", "-a")] = None,
        dataset: Annotated[str | None, typer.Option("--dataset", "-d")] = None,
        profile: Annotated[str | None, typer.Option("--profile", "-p")] = None,
        kind: Annotated[str | None, typer.Option(help="backtest or optimization.")] = None,
        state: Annotated[str | None, typer.Option(help="succeeded, failed, cancelled.")] = None,
        sort: Annotated[str, typer.Option()] = "created",
        asc: Annotated[bool, typer.Option("--asc", help="Oldest first.")] = False,
        page: int = 1,
        page_size: int = 20,
    ) -> Result:
        """List stored runs, newest first."""
        total, rows = env.store.list_runs(
            alpha, dataset, profile, kind, state, sort, not asc, page, page_size
        )
        shown = []
        for r in rows:
            m = r.get("metrics") or {}
            shown.append(
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "alpha": r.get("alpha"),
                    "dataset": r.get("dataset"),
                    "state": r.get("state"),
                    "return": render.pct(m.get("total_return")) if "total_return" in m else "-",
                    "sharpe": m.get("sharpe_ratio"),
                    "created": r.get("created_at") or r.get("created"),
                }
            )
        table = render.table(
            shown,
            [
                ("id", "Run", "l"),
                ("kind", "Kind", "l"),
                ("alpha", "Alpha", "l"),
                ("dataset", "Dataset", "l"),
                ("state", "State", "l"),
                ("return", "Return", "r"),
                ("sharpe", "Sharpe", "r"),
                ("created", "Created", "l"),
            ],
        )
        footer = f"{total} runs, page {page}" + (
            f" (next: --page {page + 1})" if page * page_size < total else ""
        )
        data = {"total": total, "page": page, "page_size": page_size, "items": rows}
        return Result("vt.runs.list.v1", data, render.join(table, footer))

    @cmd(runs_app, "show", "vt.runs.show.v1", group="runs")
    def runs_show(env: Env, run_id: str) -> Result:
        """Show one run: its request, metrics, diagnostics and risk events."""
        from vector_trading.cli.commands.backtests import _events_line, metrics_table

        run = _run(env, run_id)
        metrics = run.get("metrics") or {}
        head = render.record(
            [
                ("run", run["id"]),
                ("kind", run["kind"]),
                ("state", run.get("state")),
                ("alpha", run.get("alpha")),
                ("dataset", run.get("dataset")),
                ("profile", run.get("profile")),
                ("duration_ms", run.get("duration_ms")),
                ("error", run.get("error")),
            ]
        )
        text = render.join(
            head,
            ("Metrics\n" + metrics_table(metrics)) if metrics else "",
            _events_line(run.get("events") or []),
        )
        return Result("vt.runs.show.v1", {"run": run}, text)

    @cmd(runs_app, "export", "vt.runs.export.v1", group="runs")
    def runs_export(
        env: Env,
        run_id: str,
        what: Annotated[str, typer.Option(help="equity, trades, positions or result.")] = "equity",
        out: Annotated[
            Path | None, typer.Option("--out", "-o", help="File (default: stdout).")
        ] = None,
        fmt: Annotated[str, typer.Option("--format", help="csv or json.")] = "csv",
    ) -> Result:
        """Write one table of a run (or the whole result) to a file or stdout."""
        run = _run(env, run_id)
        if what == "result":
            payload: Any = run
        elif what in ("equity", "trades", "positions"):
            payload = env.store.get_series(run_id, what)
            if payload is None:
                raise AlphaNotFoundError(f"run '{run_id}' has no '{what}' table.")
        else:
            raise ConfigError(f"'{what}' is unknown. Use equity, trades, positions or result.")
        if fmt not in ("csv", "json"):
            raise ConfigError("--format must be csv or json.")
        text = dumps(payload) if fmt == "json" or what == "result" else _rows_csv(payload)
        if out is not None:
            out.write_text(text)
            return Result("vt.runs.export.v1", {"path": str(out), "what": what}, f"Wrote {out}")
        if env.mode == "text":
            sys.stdout.write(text if text.endswith("\n") else text + "\n")
            return Result("vt.runs.export.v1", {"what": what}, "")
        return Result("vt.runs.export.v1", {"what": what, "content": text}, "")

    @cmd(runs_app, "delete", "vt.runs.delete.v1", group="runs")
    def runs_delete(env: Env, run_id: str) -> Result:
        """Delete a stored run."""
        if not env.store.delete_run(run_id):
            raise AlphaNotFoundError(f"run '{run_id}' was not found.")
        return Result("vt.runs.delete.v1", {"deleted": run_id}, f"Deleted {run_id}")

    @cmd(runs_app, "compare", "vt.runs.compare.v1", group="runs")
    def runs_compare(
        env: Env,
        run_ids: Annotated[list[str], typer.Argument(help="Two to twelve run ids.")],
        max_points: Annotated[int, typer.Option(help="Points per equity curve.")] = 1500,
    ) -> Result:
        """Compare runs: metrics side by side and their equity curves on one time axis."""
        from vector_trading.services.series import downsample

        if not 2 <= len(run_ids) <= 12:
            raise ConfigError("compare takes between 2 and 12 run ids.")
        columns: dict[str, dict[str, float | None]] = {}
        metrics: dict[str, Any] = {}
        stamps: set[str] = set()
        for run_id in run_ids:
            run = _run(env, run_id)
            series = env.store.get_series(run_id, "equity") or {"datetime": [], "equity": []}
            columns[run_id] = dict(zip(series["datetime"], series["equity"], strict=True))
            stamps.update(series["datetime"])
            metrics[run_id] = run.get("metrics") or {}
        ordered = sorted(stamps)
        aligned: dict[str, list[Any]] = {
            "datetime": ordered,
            **{rid: [col.get(t) for t in ordered] for rid, col in columns.items()},
        }
        curves = downsample(aligned, run_ids[0], max_points) if ordered else aligned
        keys = ["total_return", "cagr", "sharpe_ratio", "max_drawdown", "trades"]
        rows = []
        for key in keys:
            row: dict[str, Any] = {"metric": key}
            for rid in run_ids:
                v = metrics[rid].get(key)
                row[rid] = (
                    render.pct(v, signed=key in c.SIGNED_METRICS)
                    if key in c.PERCENT_METRICS and isinstance(v, int | float)
                    else v
                )
            rows.append(row)
        text = render.table(rows, [("metric", "Metric", "l")] + [(r, r, "r") for r in run_ids])
        return Result("vt.runs.compare.v1", {"equity": curves, "metrics": metrics}, text)

    @cmd(runs_app, "series", "vt.runs.series.v1", group="runs")
    def runs_series(
        env: Env,
        run_id: str,
        what: Annotated[str, typer.Option(help="equity, trades or positions.")] = "equity",
        max_points: Annotated[int, typer.Option(help="Thin curves to this many points.")] = 2000,
        symbol: Annotated[str | None, typer.Option(help="Only this symbol.")] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Result:
        """A table of a run for charts and grids: equity (thinned), trades (paged), positions."""
        from vector_trading.services.series import downsample

        _run(env, run_id)
        table = env.store.get_series(run_id, what)
        if what not in ("equity", "trades", "positions"):
            raise ConfigError("'what' must be equity, trades or positions.")
        if table is None:
            raise AlphaNotFoundError(f"run '{run_id}' has no '{what}' table.")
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
        if what == "positions" and symbol is not None:
            keep = [i for i, s in enumerate(table["symbol"]) if s == symbol]
            table = {k: [v[i] for i in keep] for k, v in table.items()}
        key = (
            "equity"
            if what == "equity"
            else ("target_weight" if "target_weight" in table else next(iter(table)))
        )
        thinned = downsample(table, key, max_points)
        n = len(next(iter(thinned.values()), []))
        return Result("vt.runs.series.v1", thinned, f"{n} points of {what}")

    @cmd(runs_app, "steps", "vt.runs.steps.v1", group="runs")
    def runs_steps(
        env: Env,
        run_id: str,
        sort: Annotated[str, typer.Option(help="rank, train, test or trades.")] = "rank",
        min_trades: int = 0,
        page: int = 1,
        page_size: int = 25,
    ) -> Result:
        """The ranked combinations of an optimization run."""
        run = _run(env, run_id)
        if run["kind"] != "optimization":
            raise AlphaNotFoundError(f"run '{run_id}' is not an optimization.")
        if sort not in ("rank", "train", "test", "trades"):
            raise ConfigError("sort must be rank, train, test or trades.")
        steps: list[dict[str, Any]] = env.store.get_series(run_id, "steps") or []
        steps = [s for s in steps if (s["trades"] or 0) >= min_trades]
        if sort == "rank":
            steps.sort(key=lambda s: (s["rank"] is None, s["rank"] or 0))
        else:
            steps.sort(key=lambda s: (s.get(sort) is None, -(s.get(sort) or 0)))
        start = (page - 1) * page_size
        objective = (run.get("metrics") or {}).get("objective", "sharpe_ratio")
        data = {
            "total": len(steps),
            "page": page,
            "page_size": page_size,
            "objective": objective,
            "steps": steps[start : start + page_size],
        }
        rows = [
            {
                "rank": s["rank"],
                "params": s["params"],
                "train": s.get("train"),
                "test": s.get("test"),
            }
            for s in data["steps"]
        ]
        text = render.table(
            rows,
            [
                ("rank", "Rank", "r"),
                ("params", "Params", "l"),
                ("train", "Train", "r"),
                ("test", "Test", "r"),
            ],
        )
        return Result("vt.runs.steps.v1", data, text)
