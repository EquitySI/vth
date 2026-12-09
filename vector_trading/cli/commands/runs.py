"""``runs``: the stored backtests and optimizations (Spec 28 section 4.2)."""

import csv
import io
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import metrics_line, render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd, dumps
from vector_trading.errors import AlphaNotFoundError, CancelledError, ConfigError, StoreError

runs_app = typer.Typer(help="Stored runs.", no_args_is_help=True)

TABLES = ("equity", "trades", "positions")
VARIANTS = ("main", "train", "test", "raw", "managed", "benchmark")
FORMATS = ("parquet", "csv", "json")
OPTIMIZATION_KINDS = ("optimization", "optimize")
MAX_PAGE_SIZE = 1000
#: The name of a book run whose book file has none (``services/book.py`` ``DEFAULT_NAME``).
BOOK_NAME = "book"

_PAGE = Annotated[int, typer.Option(min=1, help="Page number, from 1.")]
_PAGE_SIZE = Annotated[int, typer.Option(min=1, max=MAX_PAGE_SIZE, help="Rows per page.")]


#: The kinds of Spec 40, which a paired device is never shown (section 10.4).
STRATEGY_KINDS = ("strategy_fit", "strategy_holdout")
STRATEGY_TABLES = ("equal_weight", "weights", "contributions", "members")


def _remote(env: Env) -> bool:
    """Whether a paired device made the call: through the gateway in remote mode, or as a
    ``vth`` process of a chat turn the device started."""
    from vector_trading.services.bots.authority import origin_of

    gateway = env.shared.extra.get("origin") if env.shared is not None else None
    return gateway == "remote" or origin_of(os.environ) == "remote"


def _run(env: Env, run_id: str) -> dict[str, Any]:
    found: dict[str, Any] = env.store.get_run(run_id)
    if found["kind"] in STRATEGY_KINDS and _remote(env):
        raise StoreError(f"run '{run_id}' was not found. List them with: vth runs list.")
    return found


def _since(value: str) -> str:
    """A ``--since`` DATE as the ``created`` text it compares with, in UTC.

    A date is the start of that day in UTC; a date and time needs its offset (``Z`` or
    ``+HH:MM``).
    """
    try:
        day = date.fromisoformat(value)
    except ValueError:
        pass
    else:
        return f"{day.isoformat()}T00:00:00Z"
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise ConfigError(
            f"--since '{value}' is not a date (2026-01-31) or a date and time with its offset "
            "(2026-01-31T09:00:00Z)."
        )
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _can_prompt(env: Env) -> bool:
    """A prompt needs a person: a terminal on stdin and no gateway or piped input."""
    if env.call.capture or env.call.stdin is not None:
        return False
    stream = sys.stdin
    return stream is not None and stream.isatty()


def _columns(blob: bytes) -> dict[str, list[Any]]:
    import polars as pl

    columns: dict[str, list[Any]] = pl.read_parquet(io.BytesIO(blob)).to_dict(as_series=False)
    return columns


def _parquet(columns: dict[str, list[Any]]) -> bytes:
    import polars as pl

    buffer = io.BytesIO()
    pl.DataFrame(columns).write_parquet(buffer, compression="zstd")
    return buffer.getvalue()


def _step_hash(env: Env, run: dict[str, Any], rank: int) -> str:
    """The ``params_hash`` of the run's step of this rank: the key of its artifacts."""
    if run["kind"] in OPTIMIZATION_KINDS:
        from vector_trading.services.backtest import params_hash

        step = env.store.get_step(run["id"], rank)
        if step is None:
            raise StoreError(f"run '{run['id']}' has no step of rank {rank}.")
        return params_hash(step["params"])
    if rank != 1:
        raise ConfigError(f"a {run['kind']} run has one step: --step must be 1.")
    hashes: list[str] = sorted({a["params_hash"] for a in env.store.list_artifacts(run["id"])})
    if len(hashes) != 1:
        raise StoreError(f"run '{run['id']}' has no stored artifacts.")
    return hashes[0]


def _artifact(
    env: Env, run: dict[str, Any], what: str, rank: int, variant: str | None
) -> tuple[str, bytes]:
    """``(format, blob)`` of one artifact of a step; without ``variant``, its only variant."""
    tag = _step_hash(env, run, rank)
    stored = [a for a in env.store.list_artifacts(run["id"]) if a["params_hash"] == tag]
    variants = sorted({a["variant"] for a in stored})
    if variant is None:
        if len(variants) != 1:
            raise ConfigError(
                f"run '{run['id']}' has the variants {', '.join(variants) or 'none'}: pick one "
                "with --variant."
            )
        variant = variants[0]
    blob = env.store.get_artifact(run["id"], tag, variant, what)
    fmt = next(a["format"] for a in stored if (a["variant"], a["artifact_type"]) == (variant, what))
    return fmt, blob


def _curve(env: Env, run: dict[str, Any]) -> dict[str, dict[str, list[Any]]]:
    """The best step's equity curve of each stored variant (a backtest: its own curve)."""
    if run["kind"] == "backtest":
        equity = env.store.get_series(run["id"], "equity")
        return {"main": equity} if equity is not None else {}
    tags = [a for a in env.store.list_artifacts(run["id"]) if a["artifact_type"] == "equity"]
    if not tags:
        return {}
    try:
        tag = _step_hash(env, run, 1)
    except StoreError:
        return {}
    return {
        a["variant"]: _columns(env.store.get_artifact(run["id"], tag, a["variant"], "equity"))
        for a in tags
        if a["params_hash"] == tag and a["format"].startswith("parquet")
    }


def _rows_csv(table: dict[str, list[Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    columns = list(table)
    writer.writerow(columns)
    for i in range(len(next(iter(table.values()), []))):
        writer.writerow([table[k][i] for k in columns])
    return out.getvalue()


def _line(metrics: dict[str, Any] | None) -> str:
    """The metrics line of a stored result; ``-`` for one with none of its keys (a failed run,
    an optimization as a whole)."""
    if not metrics or not any(key in metrics for key in metrics_line.KEYS):
        return "-"
    return metrics_line.text(metrics)


def _with_line_keys(step: dict[str, Any]) -> dict[str, Any]:
    """A step whose train and test metrics hold every key of the metrics line."""
    return {
        **step,
        "train_metrics": metrics_line.fill(step.get("train_metrics")),
        "test_metrics": metrics_line.fill(step.get("test_metrics")),
    }


def _step_lines(steps: list[dict[str, Any]]) -> str:
    """A train line and a test line of every step that has them (Spec 16 section 17.5)."""
    rows = [
        {"rank": s.get("rank"), "split": split, "line": _line(s[f"{split}_metrics"])}
        for s in steps
        for split in ("train", "test")
        if s.get(f"{split}_metrics") is not None
    ]
    if not rows:
        return ""
    columns = [("rank", "Rank", "r"), ("split", "Split", "l"), ("line", "Metrics", "l")]
    return "Metrics line\n" + render.table(rows, columns)


def _steps_text(
    steps: list[dict[str, Any]], order_by: str, total: int, page: int, page_size: int
) -> str:
    from vector_trading.services.store import step_value

    rows = [
        {
            "rank": s.get("rank"),
            "params": s.get("params"),
            "train": s.get("train"),
            "test": s.get("test"),
            "trades": s.get("trades"),
            "order": step_value(s, order_by),
        }
        for s in steps
    ]
    columns = [
        ("rank", "Rank", "r"),
        ("params", "Params", "l"),
        ("train", "Train", "r"),
        ("test", "Test", "r"),
        ("trades", "Trades", "r"),
    ]
    if order_by not in ("rank", "train", "test", "trades"):
        columns.append(("order", order_by, "r"))
    footer = f"{total} steps, page {page}" + (
        f" (next: --page {page + 1})" if page * page_size < total else ""
    )
    return render.join("Steps\n" + render.table(rows, columns), _step_lines(steps), footer)


def _curve_line(curve: dict[str, dict[str, list[Any]]]) -> str:
    if not curve:
        return "Curve: none stored"
    parts = [f"{name} {len(table.get('datetime', []))} points" for name, table in curve.items()]
    return "Curve: " + ", ".join(parts)


def _book_summary(request: dict[str, Any]) -> dict[str, Any] | None:
    """``{"name", "legs"}`` of a book run's request; ``None`` for a run of one profile."""
    book = request.get("book")
    if not isinstance(book, dict):
        return None
    name, legs = book.get("name"), book.get("legs")
    return {
        "name": name if isinstance(name, str) and name else BOOK_NAME,
        "legs": len(legs) if isinstance(legs, list) else 0,
    }


def _stored_book(env: Env, run: dict[str, Any]) -> dict[str, Any] | None:
    """The ``BookResult`` of a book run (Spec 10 section 13.6), from its stored result."""
    try:
        _fmt, blob = _artifact(env, run, "result", 1, None)
        body = json.loads(blob)
    except (StoreError, ConfigError, ValueError):
        return None
    book = body.get("book") if isinstance(body, dict) else None
    return book if isinstance(book, dict) else None


def _leg_table(run: dict[str, Any], what: str, leg: str) -> str:
    """The name a leg's table is stored under, ``equity@hedge``."""
    summary = _book_summary(run.get("request") or {})
    if summary is None:
        raise ConfigError(f"run '{run['id']}' is not a book run: --leg names a leg of a book.")
    legs = [item.get("id") for item in (run["request"]["book"].get("legs") or [])]
    if leg not in legs:
        raise ConfigError(
            f"the book of run '{run['id']}' has no leg '{leg}'. Its legs are: "
            f"{', '.join(str(i) for i in legs)}."
        )
    return f"{what}@{leg}"


def _book_legs_text(book: dict[str, Any] | None) -> str:
    """One line per leg of a book run, under the book's own line."""
    if book is None:
        return ""
    rows = [
        {
            "leg": leg["id"],
            "kind": leg["kind"],
            "profile": leg["profile"],
            "dataset": leg["dataset"],
            "weight": render.pct(leg["weight"], signed=False),
            "line": _line(leg["metrics"]),
        }
        for leg in book["legs"]
    ]
    columns = [
        ("leg", "Leg", "l"),
        ("kind", "Kind", "l"),
        ("profile", "Profile", "l"),
        ("dataset", "Dataset", "l"),
        ("weight", "Weight", "r"),
        ("line", "Metrics", "l"),
    ]
    assumptions = "\n".join(["Assumptions", *book["assumptions"]])
    return render.join(
        f"Book {book['name']}  {book['common_days']} common days",
        render.table(rows, columns),
        assumptions,
    )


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
        since: Annotated[
            str | None,
            typer.Option(help="Only runs created on or after this UTC date or date and time."),
        ] = None,
        page: _PAGE = 1,
        page_size: _PAGE_SIZE = 20,
    ) -> Result:
        """List stored runs, newest first."""
        total, rows = env.store.list_runs(
            alpha,
            dataset,
            profile,
            kind,
            state,
            sort,
            not asc,
            page,
            page_size,
            since=_since(since) if since is not None else None,
            exclude=STRATEGY_KINDS if _remote(env) else (),
        )
        shown = [
            {
                "id": r["id"],
                "kind": r["kind"],
                "alpha": r.get("alpha"),
                "dataset": r.get("dataset"),
                "state": r.get("state"),
                "metrics": _line(r.get("metrics")),
                "created": r.get("created_at") or r.get("created"),
            }
            for r in rows
        ]
        table = render.table(
            shown,
            [
                ("id", "Run", "l"),
                ("kind", "Kind", "l"),
                ("alpha", "Alpha", "l"),
                ("dataset", "Dataset", "l"),
                ("state", "State", "l"),
                ("created", "Created", "l"),
                ("metrics", "Metrics", "l"),
            ],
        )
        footer = f"{total} runs, page {page}" + (
            f" (next: --page {page + 1})" if page * page_size < total else ""
        )
        items = [
            {
                **r,
                "metrics": metrics_line.fill(r.get("metrics")),
                "book": _book_summary(r.get("request") or {}),
            }
            for r in rows
        ]
        data = {"total": total, "page": page, "page_size": page_size, "items": items}
        return Result("vt.runs.list.v1", data, render.join(table, footer))

    @cmd(runs_app, "show", "vt.runs.show.v1", group="runs")
    def runs_show(
        env: Env,
        run_id: str,
        order_by: Annotated[
            str, typer.Option("--order-by", help="Step column to order by (rank, test_cagr, ...).")
        ] = "rank",
        desc: Annotated[bool, typer.Option("--desc", help="Largest first.")] = False,
        min_trades: Annotated[int, typer.Option(min=0, help="Steps with this many trades.")] = 0,
        eligible_only: Annotated[
            bool, typer.Option("--eligible-only", help="Only eligible steps.")
        ] = False,
        page: _PAGE = 1,
        page_size: _PAGE_SIZE = 25,
        with_curve: Annotated[
            bool, typer.Option("--with-curve", help="Include the best step's equity curve.")
        ] = False,
    ) -> Result:
        """Show one run: its request, metrics, diagnostics, risk events and ranked steps."""
        from vector_trading.cli.commands.backtests import _events_line, metrics_table

        run = _run(env, run_id)
        summary = _book_summary(run.get("request") or {})
        data: dict[str, Any] = {
            "run": {**run, "metrics": metrics_line.fill(run.get("metrics")), "book": summary},
            "book": _stored_book(env, run) if summary is not None else None,
        }
        steps_text = ""
        if run["kind"] in OPTIMIZATION_KINDS:
            total, steps = env.store.list_steps(
                run["id"], order_by, desc, min_trades, eligible_only, page, page_size
            )
            data["steps"] = {
                "total": total,
                "page": page,
                "page_size": page_size,
                "order_by": order_by,
                "desc": desc,
                "items": [_with_line_keys(s) for s in steps],
            }
            steps_text = _steps_text(steps, order_by, total, page, page_size)
        if with_curve:
            data["curve"] = _curve(env, run)
        metrics = run.get("metrics") or {}
        line = _line(metrics)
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
            line if line != "-" else "",
            ("Metrics\n" + metrics_table(metrics)) if metrics else "",
            _events_line(run.get("events") or []),
            _book_legs_text(data["book"]),
            steps_text,
            _curve_line(data["curve"]) if with_curve else "",
        )
        return Result("vt.runs.show.v1", data, text)

    @cmd(runs_app, "export", "vt.runs.export.v1", group="runs")
    def runs_export(
        env: Env,
        run_id: str,
        what: Annotated[str, typer.Option(help="equity, trades, positions or result.")] = "equity",
        step: Annotated[
            int, typer.Option(min=1, help="Rank of the optimization step (default: the best).")
        ] = 1,
        variant: Annotated[
            str | None,
            typer.Option(help="main, train, test, raw, managed or benchmark."),
        ] = None,
        out: Annotated[
            Path | None, typer.Option("--out", "-o", help="File (default: stdout).")
        ] = None,
        fmt: Annotated[
            str | None,
            typer.Option(
                "--format", help="parquet, csv or json (default: from the -o suffix, else csv)."
            ),
        ] = None,
    ) -> Result:
        """Write one table of a run (or the whole result) to a file or stdout."""
        if fmt is None:
            suffix = out.suffix.lstrip(".").lower() if out is not None else ""
            fmt = suffix if suffix in FORMATS else "csv"
        if what not in (*TABLES, "result"):
            raise ConfigError(f"'{what}' is unknown. Use equity, trades, positions or result.")
        if fmt not in FORMATS:
            raise ConfigError("--format must be parquet, csv or json.")
        if variant is not None and variant not in VARIANTS:
            raise ConfigError(f"--variant must be one of {', '.join(VARIANTS)}.")
        if fmt == "parquet" and out is None:
            raise ConfigError("--format parquet writes a file: give it with -o FILE.")
        if fmt == "parquet" and what == "result":
            raise ConfigError("the result is a JSON document: use --format json.")
        run = _run(env, run_id)
        stored: Any
        if what == "result" and variant is None and step == 1:
            stored = run
        elif run["kind"] == "backtest" and variant in (None, "main"):
            if step != 1:
                raise ConfigError("a backtest run has one step: --step must be 1.")
            if what == "result":
                stored = run
            else:
                stored = env.store.get_series(run["id"], what)
                if stored is None:
                    raise AlphaNotFoundError(f"run '{run_id}' has no '{what}' table.")
        else:
            kind, blob = _artifact(env, run, what, step, variant)
            if kind.startswith("parquet"):
                stored = blob if fmt == "parquet" else _columns(blob)
            else:
                stored = json.loads(blob)
        if fmt == "parquet":
            body = stored if isinstance(stored, bytes) else _parquet(stored)
        elif fmt == "json" or what == "result":
            body = dumps(stored).encode("utf-8")
        else:
            body = _rows_csv(stored).encode("utf-8")
        if out is not None:
            out.write_bytes(body)
            return Result("vt.runs.export.v1", {"path": str(out), "what": what}, f"Wrote {out}")
        text = body.decode("utf-8")
        if env.mode == "text":
            sys.stdout.write(text if text.endswith("\n") else text + "\n")
            return Result("vt.runs.export.v1", {"what": what}, "")
        return Result("vt.runs.export.v1", {"what": what, "content": text}, "")

    @cmd(runs_app, "delete", "vt.runs.delete.v1", group="runs")
    def runs_delete(
        env: Env,
        run_id: str,
        yes: Annotated[bool, typer.Option("--yes", help="Delete without a prompt.")] = False,
    ) -> Result:
        """Delete a stored run; asks first unless --yes is given."""
        run = _run(env, run_id)
        found = run["id"]
        if not yes:
            if not _can_prompt(env):
                raise ConfigError(f"pass --yes to delete run '{found}' without a prompt.")
            if not typer.confirm(f"Delete run {found} ({run['kind']})?", err=True):
                raise CancelledError("nothing was deleted.")
        if not env.store.delete_run(found):
            raise StoreError(f"run '{run_id}' was not found.")
        return Result("vt.runs.delete.v1", {"deleted": found}, f"Deleted {found}")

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
        lines = render.table(
            [{"run": rid, "line": _line(metrics[rid])} for rid in run_ids],
            [("run", "Run", "l"), ("line", "Metrics", "l")],
        )
        table = render.table(rows, [("metric", "Metric", "l")] + [(r, r, "r") for r in run_ids])
        data = {
            "equity": curves,
            "metrics": {rid: metrics_line.fill(metrics[rid]) for rid in run_ids},
        }
        return Result("vt.runs.compare.v1", data, render.join(lines, table))

    @cmd(runs_app, "series", "vt.runs.series.v1", group="runs")
    def runs_series(
        env: Env,
        run_id: str,
        what: Annotated[str, typer.Option(help="equity, trades, positions; of a fit more.")] = (
            "equity"
        ),
        max_points: Annotated[int, typer.Option(help="Thin curves to this many points.")] = 2000,
        symbol: Annotated[str | None, typer.Option(help="Only this symbol.")] = None,
        leg: Annotated[
            str | None, typer.Option("--leg", help="A leg of a book run: its own tables.")
        ] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Result:
        """A table of a run for charts and grids: equity (thinned), trades (paged), positions."""
        from vector_trading.services.series import downsample

        run = _run(env, run_id)
        extra = STRATEGY_TABLES if run["kind"] in STRATEGY_KINDS else ()
        if what not in (*TABLES, *extra):
            raise ConfigError(f"'what' must be {', '.join((*TABLES, *extra))}.")
        name = what
        if leg is not None:
            name = _leg_table(run, what, leg)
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
        if what == "positions" and symbol is not None:
            keep = [i for i, s in enumerate(table["symbol"]) if s == symbol]
            table = {k: [v[i] for i in keep] for k, v in table.items()}
        keys = [k for k in ("equity", "target_weight", "residual") if k in table]
        key = (keys or list(table)[1:] or list(table))[0]
        # The weights of a fit are one row per fold and member: there is nothing to thin.
        thinned = table if what == "weights" else downsample(table, key, max_points)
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
        shown = steps[start : start + page_size]
        data = {
            "total": len(steps),
            "page": page,
            "page_size": page_size,
            "objective": objective,
            "steps": [_with_line_keys(s) for s in shown],
        }
        rows = [
            {
                "rank": s["rank"],
                "params": s["params"],
                "train": s.get("train"),
                "test": s.get("test"),
            }
            for s in shown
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
        return Result("vt.runs.steps.v1", data, render.join(text, _step_lines(shown)))
