"""``sources``, ``data`` (datasets), ``ohlcv`` (the bar store): Spec 28 section 4.2."""

import contextlib
import json
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands.dispatch_on import On, run_on
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError, DataError

sources_app = typer.Typer(help="Data sources: markets, groups and symbols.", no_args_is_help=True)
data_app = typer.Typer(help="Datasets: download, list, query, merge.", no_args_is_help=True)
ohlcv_app = typer.Typer(help="The OHLCV bar store.", no_args_is_help=True)


def grid(result: dict[str, Any]) -> str:
    """A ``{columns, rows, total}`` query result as a table with a footer."""
    columns = result["columns"]
    rows = [dict(zip(columns, row, strict=True)) for row in result["rows"]]
    numeric = {"open", "high", "low", "close", "volume"}
    table = render.table(rows, [(k, k, "r" if k in numeric else "l") for k in columns])
    total = result.get("total")
    footer = f"{len(rows)} of {total} rows" if total is not None else ""
    return render.join(table, footer)


def _http_progress(env: Env) -> Any:
    def progress(percent: float, text: str, info: dict[str, Any]) -> None:
        env.progress("download", percent, text, **info)

    return progress


def parse_symbol_map(items: list[str] | None) -> dict[str, str]:
    """``--symbol-map RAW=NAME`` options (repeated or comma-separated) as a dict."""
    out: dict[str, str] = {}
    for pair in (p for item in items or [] for p in c.csv(item) or []):
        # the last '=' splits: a vendor symbol may contain one (EURUSD=X)
        symbol, _, name = pair.rpartition("=")
        symbol, name = symbol.strip(), name.strip()  # the source decides about case
        if not symbol or not name:
            raise ConfigError(f"--symbol-map '{pair}' must look like RAW=NAME.")
        if out.setdefault(symbol, name) != name:
            raise ConfigError(f"--symbol-map names '{symbol}' twice with different names.")
    return out


def parse_renames(items: list[str] | None) -> dict[str, str | dict[str, str]] | None:
    """``--rename DATASET:PREFIX_`` or ``DATASET:OLD=NEW[,OLD=NEW]`` as a ``rename_map``."""
    prefixes: dict[str, str] = {}
    maps: dict[str, dict[str, str]] = {}
    for item in items or []:
        dataset_id, _, rule = item.partition(":")
        if not dataset_id or not rule:
            raise ConfigError(
                f"--rename '{item}' must look like DATASET:PREFIX_ or DATASET:OLD=NEW."
            )
        if "=" not in rule:
            if prefixes.setdefault(dataset_id, rule) != rule:
                raise ConfigError(f"--rename gives '{dataset_id}' two prefixes.")
            continue
        for pair in c.csv(rule) or []:
            old, _, new = pair.rpartition("=")
            if not old or not new:
                raise ConfigError(f"--rename '{item}': '{pair}' must look like OLD=NEW.")
            if maps.setdefault(dataset_id, {}).setdefault(old, new) != new:
                raise ConfigError(f"--rename names '{dataset_id}:{old}' twice.")
    both = sorted(set(prefixes) & set(maps))
    if both:
        raise ConfigError(
            f"--rename gives {', '.join(both)} a prefix and a symbol map. Use one of them."
        )
    return {**prefixes, **maps} or None


def _venues_text(info: dict[str, Any]) -> str:
    """The venues of a dataset in words, as the list shows them."""
    if info.get("kind") == "sample":
        return "Generated sample"
    venues = info.get("venues") or []
    return ", ".join(f"{v['source']} {v['market']}" for v in venues) or "Unknown venue"


def _plan_text(plan: dict[str, Any]) -> str:
    """``data download --check`` as text: the requests, then the totals and the refusals."""
    rows = [
        {
            "source": f"{r['source']}/{r['market']}",
            "symbols": ", ".join(r["symbols"][:6]) + (" ..." if len(r["symbols"]) > 6 else ""),
            "period": f"{r['start'][:10]} to {r['end'][:10]}",
            "chunks": r["chunks"],
        }
        for r in plan["requests"]
    ]
    table = render.table(
        rows,
        [
            ("source", "Source", "l"),
            ("symbols", "Symbols", "l"),
            ("period", "Period", "l"),
            ("chunks", "Requests", "r"),
        ],
    )
    pairs: list[tuple[str, Any]] = [
        ("dataset", plan["dataset_id"]),
        ("mode", plan["mode"]),
        ("held", len(plan["held"])),
        ("missing", ", ".join(plan["missing"]) or "none"),
        ("requests", plan["chunks"]),
        ("rows", f"at most {plan['rows']}"),
    ]
    pairs += [("warning", text) for text in plan["warnings"]]
    pairs += [(f"refused ({r['field']})", r["message"]) for r in plan["refusals"]]
    note = "Nothing was written." if not plan["refusals"] else "The download would be refused."
    return render.join(table if rows else "", render.record(pairs), note)


def _follow_result(env: Env, dataset_id: str | None, note: str = "") -> Result:
    """The follow list as ``vt.data.follow.v1``; ``dataset_id`` is the one a command changed."""
    from vector_trading.services import follows

    data = follows.listing(env.settings)
    names = [item["dataset"] for item in data["items"]]
    data.update(dataset=dataset_id, following=None if dataset_id is None else dataset_id in names)
    columns = [
        ("dataset", "Dataset", "l"),
        ("since", "Since", "l"),
        ("state", "State", "l"),
        ("restarts", "Restarts", "r"),
        ("error", "Last error", "l"),
    ]
    idle = data["items"] and not data["running"]
    text = render.join(
        note,
        render.table(data["items"], columns) if names else "No dataset is followed.",
        "No server runs on this home: start `vth serve` to keep them current." if idle else "",
    )
    return Result("vt.data.follow.v1", data, text)


def _held_info(env: Env, dataset_id: str) -> dict[str, Any]:
    from vector_trading.services import data as data_service

    info = data_service.dataset_info(env.settings, dataset_id)
    keys = ("rows", "symbols", "start", "end", "size_bytes")
    return {"dataset_id": dataset_id, **{k: info.get(k) for k in keys}}


def add(app: typer.Typer) -> None:
    app.add_typer(sources_app, name="sources")
    app.add_typer(data_app, name="data")
    app.add_typer(ohlcv_app, name="ohlcv")

    # -- sources -------------------------------------------------------------------------------

    @cmd(sources_app, "list", "vt.sources.list.v1", group="sources")
    def sources_list(env: Env) -> Result:
        """List the data sources and their markets."""
        from vector_trading.services.sources import describe_sources

        sources = describe_sources()
        rows = [
            {
                "source": s["id"],
                "market": m["id"],
                "name": m["name"],
                "kind": m["kind"],
                "currency": m["currency"],
                "intervals": ",".join(m["intervals"]),
                "tradable": m["tradable"],
            }
            for s in sources
            for m in s["markets"]
        ]
        text = render.table(
            rows,
            [
                ("source", "Source", "l"),
                ("market", "Market", "l"),
                ("name", "Name", "l"),
                ("kind", "Kind", "l"),
                ("currency", "Cur", "l"),
                ("intervals", "Intervals", "l"),
                ("tradable", "Tradable", "l"),
            ],
        )
        return Result("vt.sources.list.v1", {"items": sources}, text)

    @cmd(sources_app, "groups", "vt.sources.groups.v1", group="sources")
    def sources_groups(
        env: Env, source: str, market: Annotated[str, typer.Option("--market", "-m")]
    ) -> Result:
        """List the symbol groups of a market (indices, baskets)."""
        from vector_trading.services.sources import get_source

        src = get_source(source, env.http())
        rows = [
            {"id": g.id, "name": g.name, "count": g.count} for g in src.groups(src.market(market))
        ]
        text = render.table(
            rows, [("id", "Group", "l"), ("name", "Name", "l"), ("count", "Count", "r")]
        )
        return Result("vt.sources.groups.v1", {"items": rows}, text)

    @cmd(sources_app, "symbols", "vt.sources.symbols.v1", group="sources")
    def sources_symbols(
        env: Env,
        source: str,
        market: Annotated[str, typer.Option("--market", "-m")],
        group: Annotated[str | None, typer.Option("--group", "-g")] = None,
        query: Annotated[str | None, typer.Option("--query", "-q")] = None,
        limit: int = 200,
    ) -> Result:
        """List or search the symbols of a market."""
        from vector_trading.services.sources import get_source

        src = get_source(source, env.http())
        rows = [s.to_dict() for s in src.symbols(src.market(market), group, query, limit)]
        text = render.table(
            rows,
            [
                (k, k.capitalize(), "l")
                for k in ("symbol", "name", "exchange", "kind")
                if rows and k in rows[0]
            ],
        )
        return Result("vt.sources.symbols.v1", {"items": rows}, text)

    # -- datasets ------------------------------------------------------------------------------

    @cmd(data_app, "list", "vt.data.list.v1", group="data")
    def data_list(
        env: Env,
        everything: Annotated[
            bool,
            typer.Option(
                "--all",
                help="Also every broker market at 1m and 1d that has no dataset yet.",
            ),
        ] = False,
    ) -> Result:
        """List the datasets in the data directory."""
        from vector_trading.services import data_list as listing

        rows, warnings = listing.items(env.settings, everything)
        shown = [
            {
                "id": r["id"],
                "rows": r.get("rows"),
                "symbols": len(r.get("symbols") or []),
                "interval": r.get("interval"),
                "start": (r.get("start") or "")[:10],
                "end": (r.get("end") or "")[:10],
                "source": r.get("source"),
                "kind": r.get("kind"),
                "venues": _venues_text(r),
                "valid": r.get("valid"),
                "state": r["state"],
            }
            for r in rows
        ]
        text = render.table(
            shown,
            [
                ("id", "Dataset", "l"),
                ("rows", "Rows", "r"),
                ("symbols", "Symbols", "r"),
                ("interval", "Interval", "l"),
                ("start", "Start", "l"),
                ("end", "End", "l"),
                ("source", "Source", "l"),
                ("kind", "Kind", "l"),
                ("venues", "Venues", "l"),
                ("valid", "Valid", "l"),
                ("state", "State", "l"),
            ],
        )
        return Result("vt.data.list.v1", {"items": rows}, text, warnings=warnings)

    @cmd(data_app, "show", "vt.data.show.v1", group="data")
    def data_show(env: Env, dataset_id: str) -> Result:
        """Show one dataset: facts, venues, columns and how it was made."""
        from vector_trading.services import catalog, data, dataset_meta
        from vector_trading.services import data_list as listing

        warnings: list[str] = []
        info = listing.describe(env.settings, data.dataset_info(env.settings, dataset_id), warnings)
        columns = catalog.columns(env.settings, dataset_id)
        path = data._path(env.settings, dataset_id)
        meta = None  # a file without a sidecar has no recorded recipe
        if dataset_meta.sidecar_path(path).is_file():
            with contextlib.suppress(DataError):  # ``problems`` of ``info`` says why
                meta = dataset_meta.load(path)
        instruments = meta["instruments"] if meta else []
        out = {**info, "columns": columns, "instruments": instruments, "recipe": meta}
        out["missing"] = listing.missing(env.settings, info)
        request = ((meta or {}).get("origin") or {}).get("request")
        head = render.record(
            [
                (k, info.get(k))
                for k in (
                    "id",
                    "rows",
                    "interval",
                    "start",
                    "end",
                    "size_bytes",
                    "fingerprint",
                    "source",
                    "market",
                    "kind",
                )
            ]
            + [("venues", _venues_text(info))]
            + [(k, info[k]) for k in ("state", "memory_bytes", "cached")]
            + [(k, info[k]) for k in ("market_id", "error") if info[k]]
        )
        text = render.join(
            head,
            "Symbols\n  " + ", ".join(info.get("symbols") or [])[:300],
            "Columns\n" + render.table(columns, [("name", "Name", "l"), ("dtype", "Type", "l")]),
            ("Download request\n" + render.record(list(request.items()), 2)) if request else "",
            "Listed, not held\n  " + ", ".join(out["missing"])[:300] if out["missing"] else "",
        )
        return Result("vt.data.show.v1", out, text, warnings=warnings)

    @cmd(data_app, "preview", "vt.data.preview.v1", group="data")
    def data_preview(
        env: Env,
        dataset_id: str,
        symbol: Annotated[str | None, typer.Option("--symbol")] = None,
        limit: int = 20,
        offset: Annotated[int, typer.Option(help="Rows to skip before the first one shown.")] = 0,
    ) -> Result:
        """The first rows of a dataset, or a page of them from --offset."""
        from vector_trading.services import data

        out = data.preview(env.settings, dataset_id, symbol, limit, offset)
        return Result("vt.data.preview.v1", out, grid(out))

    @cmd(data_app, "query", "vt.data.query.v1", group="data")
    def data_query(
        env: Env,
        dataset_id: str,
        columns: Annotated[str | None, typer.Option(help="Comma-separated columns.")] = None,
        symbols: Annotated[str | None, typer.Option(help="Comma-separated symbols.")] = None,
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        filters: Annotated[
            str | None, typer.Option(help='JSON list: [{"column":"close","op":">","value":10}]')
        ] = None,
        sort: str | None = None,
        desc: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> Result:
        """Rows with a column selection, symbols, period, filters, sort and paging."""
        from vector_trading.services import dataset_query

        out = dataset_query.query(
            env.settings,
            dataset_id,
            columns=c.csv(columns),
            symbols=c.csv(symbols),
            start=start,
            end=end,
            filters=c.json_arg(env, filters, "--filters") or [],
            sort=sort,
            descending=desc,
            offset=offset,
            limit=limit,
        )
        return Result("vt.data.query.v1", out, grid(out))

    @cmd(data_app, "bars", "vt.data.bars.v1", group="data")
    def data_bars(
        env: Env,
        dataset_id: str,
        symbol: Annotated[str, typer.Option("--symbol")],
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        max_points: int = 2000,
    ) -> Result:
        """OHLCV of one symbol for a chart, thinned to at most max-points."""
        from vector_trading.services import data

        out = data.bars(env.settings, dataset_id, symbol, start, end, max_points)
        n = len(out["datetime"])
        return Result("vt.data.bars.v1", out, f"{n} bars of {symbol}")

    @cmd(data_app, "stats", "vt.data.stats.v1", group="data")
    def data_stats(
        env: Env,
        dataset_id: str,
        symbols: Annotated[str | None, typer.Option()] = None,
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
    ) -> Result:
        """Column statistics and per-symbol coverage of a dataset."""
        from vector_trading.services import dataset_query

        out = dataset_query.stats(env.settings, dataset_id, c.csv(symbols), start, end)
        return Result("vt.data.stats.v1", out, render.generic(out))

    @cmd(data_app, "anomalies", "vt.data.anomalies.v1", group="data")
    def data_anomalies(
        env: Env,
        dataset_id: str,
        a: Annotated[str, typer.Option("--a", help="Symbol A, for example BTC_BINANCE.")],
        b: Annotated[str, typer.Option("--b", help="Symbol B, the reference of the spread.")],
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        threshold_pct: Annotated[
            float, typer.Option(help="Spike and wick threshold in percent.")
        ] = 10.0,
        z_threshold: Annotated[
            float, typer.Option(help="Spread z-score threshold (uses the whole period).")
        ] = 4.0,
        max_points: int = 500,
        max_anomalies: int = 200,
    ) -> Result:
        """Spread of symbol A against B in bps and flagged bars of one dataset (read-only)."""
        from vector_trading.services import dataset_compare

        out = dataset_compare.compare(
            env.settings, dataset_id, a, b, start=start, end=end, threshold_pct=threshold_pct,
            z_threshold=z_threshold, max_points=max_points, max_anomalies=max_anomalies,
        )  # fmt: skip
        return Result("vt.data.anomalies.v1", out, lambda: dataset_compare.text(out))

    @cmd(data_app, "values", "vt.data.values.v1", group="data")
    def data_values(
        env: Env,
        dataset_id: str,
        column: str,
        query: Annotated[str | None, typer.Option("--query", "-q")] = None,
        limit: int = 50,
    ) -> Result:
        """The distinct values of a column with their counts."""
        from vector_trading.services import dataset_query

        rows = dataset_query.values(env.settings, dataset_id, column, query, limit)
        text = render.table(rows, [("value", "Value", "l"), ("count", "Count", "r")])
        return Result("vt.data.values.v1", {"items": rows}, text)

    @cmd(data_app, "merge", "vt.data.merge.v1", group="data")
    def data_merge(
        env: Env,
        datasets: Annotated[list[str], typer.Argument(help="Two or more dataset ids.")],
        save_as: Annotated[
            str | None, typer.Option(help="Save the result as this dataset.")
        ] = None,
        mode: Annotated[str, typer.Option(help="union or join.")] = "union",
        how: Annotated[str, typer.Option(help="outer, inner or left (join).")] = "outer",
        prefer: Annotated[
            str, typer.Option(help="first or last wins on a duplicate key.")
        ] = "last",
        symbols: str | None = None,
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        rename: Annotated[
            list[str] | None,
            typer.Option(
                help="Rename symbols of one dataset before merging: DATASET:PREFIX_ or "
                "DATASET:OLD=NEW[,OLD=NEW] (repeat)."
            ),
        ] = None,
    ) -> Result:
        """Merge datasets (union of rows or join of columns)."""
        from vector_trading.services import dataset_query

        body = {
            "datasets": datasets,
            "mode": mode,
            "how": how,
            "prefer": prefer,
            "symbols": c.csv(symbols),
            "start": start,
            "end": end,
            "save_as": save_as,
            "rename_map": parse_renames(rename),
        }
        out = dataset_query.merge(env.settings, body)
        scalars = [(k, v) for k, v in out.items() if not isinstance(v, dict | list)]
        return Result("vt.data.merge.v1", out, render.record(scalars))

    @cmd(data_app, "delete", "vt.data.delete.v1", group="data")
    def data_delete(env: Env, dataset_id: str) -> Result:
        """Delete a dataset and its provenance file; it is no longer followed."""
        from vector_trading.services import data, follows

        data.delete_dataset(env.settings, dataset_id)
        follows.unfollow(env.settings, dataset_id)
        return Result("vt.data.delete.v1", {"deleted": dataset_id}, f"Deleted {dataset_id}")

    @cmd(data_app, "sample", "vt.data.sample.v1", group="data")
    def data_sample(
        env: Env,
        dataset_id: Annotated[str, typer.Argument()] = "sample_panel",
        symbols: int = 5,
        bars: int = 1500,
        interval: str = "60m",
        seed: int = 7,
    ) -> Result:
        """Write the seeded synthetic sample panel (geometric random walks, volatility regimes)."""
        from vector_trading.services import data

        info = data.generate_sample(env.settings, dataset_id, symbols, bars, interval, seed)
        return Result(
            "vt.data.sample.v1",
            info,
            f"Wrote {info['id']}: {info['rows']} rows, {len(info['symbols'])} symbols",
        )

    @cmd(data_app, "import", "vt.data.import.v1", group="data")
    def data_import(
        env: Env,
        source: Annotated[
            str,
            typer.Argument(
                help="A .parquet or .csv path (on your own terminal only), or - for stdin."
            ),
        ],
        dataset_id: Annotated[str, typer.Option("--id", help="Dataset id to write.")],
        filename: Annotated[
            str | None, typer.Option(help="Name of the file (sets the type).")
        ] = None,
        base64_input: Annotated[
            bool, typer.Option("--base64", help="Standard input is base64 text (browsers).")
        ] = False,
        venue_source: Annotated[
            str | None,
            typer.Option("--source", help="Source id of the bars, such as 'binance'."),
        ] = None,
        venue_market: Annotated[
            str | None,
            typer.Option("--market", help="Market id of the bars, such as 'spot-usdt'."),
        ] = None,
    ) -> Result:
        """Add a Parquet or CSV panel file to the datasets after validating it."""
        import base64

        from vector_trading.services import data, data_export

        carried = None
        if source == "-":
            if not filename:
                raise ConfigError("--filename is required when reading standard input.")
            raw = env.stdin_text()
            content = base64.b64decode(raw) if base64_input else raw.encode()
            name = filename
        else:
            c.local_file(
                source,
                "data import",
                "FILE",
                "Pass the file as - on standard input with --filename (and --base64 for Parquet).",
            )
            path = Path(source)
            if not path.is_file():
                raise ConfigError(f"file '{path}' does not exist.")
            carried = data_export.read_beside(path)
            content, name = path.read_bytes(), filename or path.name
        info = data.save_upload(
            env.settings, dataset_id, name, content, venue_source, venue_market, carried
        )
        problems = data.panel_problems(data.read_frame(env.settings, info["id"]))
        for line in data.warning_lines(problems):
            env.notice(line)
        return Result("vt.data.import.v1", info, f"Imported {info['id']}: {info['rows']} rows")

    @cmd(data_app, "validate", "vt.data.validate.v1", group="data", gateway=False)
    def data_validate(
        env: Env,
        target: Annotated[
            str, typer.Argument(help="A dataset id, or a file path (on your own terminal only).")
        ],
        profile: Annotated[
            str | None,
            typer.Option(
                "--profile", help="Market profile id; adds the session and trading-day checks."
            ),
        ] = None,
    ) -> Result:
        """Check a panel file or dataset against every panel rule; list errors and warnings."""
        import polars as pl

        from vector_trading.cli import runner
        from vector_trading.services import data, profiles

        if runner._typed_local((target,)):
            path = Path(target)
            if path.is_file():
                frame = pl.read_parquet(path) if path.suffix == ".parquet" else pl.read_csv(path)
            else:
                frame = data.read_frame(env.settings, target)
        else:
            # Any other caller names a dataset id; a path is refused before it is touched.
            if not data.ID_RE.fullmatch(target):
                c.local_file(
                    target,
                    "data validate",
                    "FILE",
                    "Give a dataset id, or import the file with data import - first.",
                )
            frame = data.read_frame(env.settings, target)
        market = profiles.get_profile(env.settings, profile) if profile else None
        problems = data.panel_problems(frame, market)
        errors = sum(1 for p in problems if p["severity"] == "error")
        out = {
            "valid": errors == 0,
            "problems": problems[:100],
            "problem_count": len(problems),
            "error_count": errors,
            "warning_count": len(problems) - errors,
        }
        lines = [f"  - {p['severity']} {p['rule']}: {p['message']}" for p in problems[:100]]
        if len(problems) > 100:
            lines.append(f"  ... {len(problems) - 100} more")
        head = "Valid." if not errors else f"Invalid: {errors} error(s)."
        if len(problems) > errors:
            head += f" {len(problems) - errors} warning(s)."
        result = Result("vt.data.validate.v1", out, "\n".join([head, *lines]))
        result.exit_code = 0 if not errors else 1
        return result

    @cmd(data_app, "inspect", "vt.data.inspect.v1", group="data", gateway=False)
    def data_inspect(
        env: Env,
        path: Annotated[str, typer.Argument(help="A file path (on your own terminal only).")],
    ) -> Result:
        """Schema, rows, symbols and date range of a Parquet or CSV file."""
        from vector_trading.services import data_read

        c.local_file(
            path, "data inspect", "PATH", "Import the file with data import - and use data show."
        )
        file = Path(path)
        if not file.is_file():
            raise ConfigError(f"file '{file}' does not exist.")
        out = data_read.inspect_file(file)
        text = render.join(
            render.record([(k, v) for k, v in out.items() if k != "columns"]),
            render.table(
                out["columns"],
                [("name", "Column", "l"), ("dtype", "Type", "l"), ("nulls", "Nulls", "r")],
            ),
        )
        return Result("vt.data.inspect.v1", out, text)

    # -- download, refresh, live, quotes -------------------------------------------------------

    @cmd(data_app, "download", "vt.data.download.v1", group="data", stream=True)
    def data_download(
        env: Env,
        dataset_id: Annotated[str, typer.Option("--id", help="Dataset id to write.")],
        source: Annotated[str | None, typer.Option("--source", "-s")] = None,
        market: Annotated[str | None, typer.Option("--market", "-m")] = None,
        symbols: Annotated[str | None, typer.Option(help="Comma-separated symbols.")] = None,
        interval: Annotated[str | None, typer.Option(help="1d unless the id says 1m.")] = None,
        start: str | None = None,
        end: str | None = None,
        mode: Annotated[str, typer.Option(help="replace or merge.")] = "replace",
        scale: Annotated[
            float | None, typer.Option(help="Multiply prices (VN30 futures: 100000).")
        ] = None,
        symbol_map: Annotated[
            list[str] | None,
            typer.Option(help="Name a symbol in the dataset: RAW=NAME (repeat)."),
        ] = None,
        symbol_template: Annotated[
            str | None,
            typer.Option(help="Name every symbol, e.g. {symbol}_{source} (also {market})."),
        ] = None,
        legs: Annotated[
            str | None,
            typer.Option(
                help="Several sources in one dataset, instead of --source, --market and "
                '--symbols: [{"source":..,"market":..,"symbols":[..],"symbol_map":{..},'
                '"scale":..}] as JSON, @file or - (stdin).'
            ),
        ] = None,
        check: Annotated[
            bool,
            typer.Option(
                "--check",
                help="Only say what the download would do: the symbols held and missing, the "
                "requests, the rows and the refusals. Writes nothing and sends nothing.",
            ),
        ] = False,
        missing_only: Annotated[
            bool,
            typer.Option(
                "--missing-only",
                help="Download only the symbols the dataset does not hold, merged into it.",
            ),
        ] = False,
        on: On = None,
    ) -> Result:
        """Download history into a dataset (and the bar store). The id of a broker market's
        dataset (<market>_<bar>, such as binance_spot_1d) alone downloads its symbol list."""
        if check and on is not None:
            raise ConfigError("--check reads this machine's data: leave out --on.")
        if on is not None:
            return run_on(env, "data download", on, locals())
        from vector_trading.services import download_plan, downloads, markets

        period = {"start": start, "end": end, "dataset_id": dataset_id, "mode": mode}
        if markets.of_dataset(dataset_id):
            chosen = {
                "--source": source,
                "--market": market,
                "--symbols": symbols,
                "--legs": legs,
                "--scale": scale,
                "--symbol-map": symbol_map or None,
                "--symbol-template": symbol_template,
            }
            given = [name for name, value in chosen.items() if value is not None]
            if given:
                raise typer.BadParameter(
                    f"'{dataset_id}' is the dataset of a broker market, and its symbol list "
                    f"says what to download. Leave out {', '.join(given)}."
                )
            body: dict[str, Any] = {**period, "by_list": True, "interval": interval}
        elif legs is None and not (source and market and symbols is not None):
            raise ConfigError("give --source, --market and --symbols, or --legs.")
        else:
            body = {
                **period,
                "source": source,
                "market": market,
                "symbols": c.csv(symbols),
                "legs": c.json_arg(env, legs, "--legs"),
                "symbol_map": parse_symbol_map(symbol_map),
                "symbol_template": symbol_template,
                "interval": interval or "1d",
                "scale": scale,
            }
        if check:
            planned = download_plan.plan(env.settings, body, missing_only=missing_only)
            return Result("vt.data.download.v1", planned, lambda: _plan_text(planned))
        if missing_only:
            narrowed = download_plan.missing_body(env.settings, body)
            if narrowed is None:
                info = {**_held_info(env, dataset_id), "downloaded_rows": 0, "skipped": []}
                return Result("vt.data.download.v1", info, "Nothing is missing: nothing ran.")
            body = narrowed
        result = downloads.run_download(
            env.settings,
            body,
            cancel=env.cancel,
            progress=_http_progress(env),
            log=env.notice,
            http=env.http(),
        )
        scalars = [(k, v) for k, v in result.items() if not isinstance(v, dict | list)]
        return Result("vt.data.download.v1", result, render.record(scalars))

    @cmd(data_app, "refresh", "vt.data.refresh.v1", group="data", stream=True)
    def data_refresh(env: Env, dataset_id: str) -> Result:
        """Download a dataset again from its last bar, with the same request."""
        from vector_trading.services import downloads

        body = downloads.refresh_body(env.settings, dataset_id)
        result = downloads.run_download(
            env.settings,
            body,
            cancel=env.cancel,
            progress=_http_progress(env),
            log=env.notice,
            http=env.http(),
        )
        scalars = [(k, v) for k, v in result.items() if not isinstance(v, dict | list)]
        return Result("vt.data.refresh.v1", result, render.record(scalars))

    @cmd(data_app, "live", "vt.data.live.v1", group="data", stream=True)
    def data_live(
        env: Env,
        dataset_id: str,
        poll: Annotated[float | None, typer.Option(help="Seconds between polls.")] = None,
        max_polls: Annotated[int | None, typer.Option(help="Stop after this many polls.")] = None,
    ) -> Result:
        """Keep a dataset current with closed bars until cancelled (Ctrl-C)."""
        from vector_trading.services import downloads

        def emit(kind: str, payload: dict[str, Any]) -> None:
            if env.mode == "text":
                typer.echo(f"{kind}  {json.dumps(payload, default=str)[:200]}")
            else:
                env.event(kind, **payload)

        result = downloads.run_live(
            env.settings,
            dataset_id,
            env.cancel,
            emit,
            log=env.notice,
            http=env.http(),
            poll=poll,
            max_polls=max_polls,
        )
        return Result("vt.data.live.v1", result, render.generic(result))

    @cmd(data_app, "follow", "vt.data.follow.v1", group="data")
    def data_follow(
        env: Env,
        dataset_id: Annotated[str | None, typer.Argument(help="The dataset to follow.")] = None,
        listed: Annotated[
            bool, typer.Option("--list", help="List the followed datasets and their feeds.")
        ] = False,
    ) -> Result:
        """Keep a dataset current 24/7 while `vth serve` runs, until `data unfollow`."""
        from vector_trading.services import follows

        if listed == (dataset_id is not None):
            raise ConfigError("name one dataset to follow, or give --list.")
        if dataset_id is None:
            return _follow_result(env, None)
        new = follows.follow(env.settings, dataset_id)
        said = "Following" if new else "Already following"
        return _follow_result(env, dataset_id, f"{said} {dataset_id}")

    @cmd(data_app, "unfollow", "vt.data.follow.v1", group="data")
    def data_unfollow(env: Env, dataset_id: str) -> Result:
        """Stop following a dataset; its data stays."""
        from vector_trading.services import follows

        gone = follows.unfollow(env.settings, dataset_id)
        said = "No longer following" if gone else "Was not following"
        return _follow_result(env, dataset_id, f"{said} {dataset_id}")

    @cmd(data_app, "quotes", "vt.data.quotes.v1", group="data")
    def data_quotes(env: Env, dataset_id: str) -> Result:
        """The latest prices of a dataset's symbols from its source."""
        from vector_trading.services import downloads

        rows = downloads.quotes(env.settings, dataset_id, env.http())
        text = render.table(
            rows,
            [
                (k, k.capitalize(), "r" if k == "price" else "l")
                for k in ("symbol", "price", "change_pct", "time")
                if rows and k in rows[0]
            ],
        )
        return Result("vt.data.quotes.v1", {"items": rows}, text)

    # -- the OHLCV store -----------------------------------------------------------------------

    def _selection(
        env: Env,
        symbols: str | None,
        instruments: str | None,
        markets: str | None,
        sources: str | None,
        interval: str | None,
        start: str | None,
        end: str | None,
        selection: str | None,
    ) -> dict[str, Any]:
        sel = c.read_mapping(env, selection, "--selection")
        for key, value in (
            ("symbols", c.csv(symbols)),
            ("instruments", c.csv(instruments)),
            ("markets", c.csv(markets)),
            ("sources", c.csv(sources)),
            ("interval", interval),
            ("start", start),
            ("end", end),
        ):
            if value is not None:
                sel[key] = value
        return sel

    @cmd(ohlcv_app, "catalog", "vt.ohlcv.catalog.v1", group="ohlcv")
    def ohlcv_catalog(env: Env) -> Result:
        """What the bar store holds: instruments, bar sizes and periods."""
        from vector_trading.services import ohlcv

        out = ohlcv.catalog(env.settings)
        rows = out.get("instruments") or out.get("items") or []
        text = render.table(rows, [(k, k, "l") for k in (rows[0] if rows else {})][:8])
        return Result("vt.ohlcv.catalog.v1", out, text)

    @cmd(ohlcv_app, "query", "vt.ohlcv.query.v1", group="ohlcv")
    def ohlcv_query(
        env: Env,
        symbols: str | None = None,
        instruments: str | None = None,
        markets: str | None = None,
        sources: str | None = None,
        interval: str | None = None,
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        selection: Annotated[str | None, typer.Option(help="Selection as JSON or @file.")] = None,
        columns: Annotated[str | None, typer.Option(help="Comma-separated columns.")] = None,
        sort: str | None = None,
        desc: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> Result:
        """Query stored bars."""
        from vector_trading.services import ohlcv

        sel = _selection(
            env, symbols, instruments, markets, sources, interval, start, end, selection
        )
        out = ohlcv.query(
            env.settings,
            sel,
            columns=c.csv(columns),
            sort=sort,
            descending=desc,
            offset=offset,
            limit=limit,
        )
        return Result("vt.ohlcv.query.v1", out, grid(out))

    @cmd(ohlcv_app, "bars", "vt.ohlcv.bars.v1", group="ohlcv")
    def ohlcv_bars(env: Env, instrument: str, interval: str, max_points: int = 600) -> Result:
        """Bars of one instrument, thinned to at most max-points."""
        from vector_trading.services import ohlcv

        out = ohlcv.bars(env.settings, instrument, interval, max_points)
        n = len(next(iter(out.values()), []))
        return Result("vt.ohlcv.bars.v1", out, f"{n} bars of {instrument} at {interval}")

    @cmd(ohlcv_app, "panel", "vt.ohlcv.panel.v1", group="ohlcv")
    def ohlcv_panel(
        env: Env,
        symbols: str | None = None,
        instruments: str | None = None,
        markets: str | None = None,
        sources: str | None = None,
        interval: str | None = None,
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        selection: Annotated[str | None, typer.Option(help="Selection as JSON or @file.")] = None,
        save_as: Annotated[str | None, typer.Option(help="Save the panel as this dataset.")] = None,
        limit: int = 20,
    ) -> Result:
        """Preview the panel a selection gives, or save it as a dataset to backtest."""
        from vector_trading.services import ohlcv

        sel = _selection(
            env, symbols, instruments, markets, sources, interval, start, end, selection
        )
        out = (
            ohlcv.materialize(env.settings, sel, save_as, limit)
            if save_as
            else ohlcv.preview(env.settings, sel, limit)
        )
        text = render.join(
            f"interval {out.get('interval')}  saved {out.get('saved') or '-'}",
            render.table(
                out.get("instruments") or [],
                [(k, k, "l") for k in ("instrument", "read_at", "rows", "first", "last")],
            ),
            grid(out),
        )
        return Result("vt.ohlcv.panel.v1", out, text)

    @cmd(ohlcv_app, "delete", "vt.ohlcv.delete.v1", group="ohlcv")
    def ohlcv_delete(
        env: Env,
        symbols: str | None = None,
        instruments: str | None = None,
        markets: str | None = None,
        sources: str | None = None,
        interval: str | None = None,
        start: Annotated[str | None, typer.Option("--from")] = None,
        end: Annotated[str | None, typer.Option("--to")] = None,
        selection: str | None = None,
    ) -> Result:
        """Delete the stored bars a selection matches."""
        from vector_trading.services import ohlcv

        sel = _selection(
            env, symbols, instruments, markets, sources, interval, start, end, selection
        )
        removed = ohlcv.remove(env.settings, sel)
        return Result("vt.ohlcv.delete.v1", {"removed": removed}, f"Removed {removed} rows")

    @cmd(ohlcv_app, "sync", "vt.ohlcv.sync.v1", group="ohlcv")
    def ohlcv_sync(env: Env) -> Result:
        """Put every downloaded dataset into the store."""
        from vector_trading.services import downloads

        out = downloads.sync_ohlcv(env.settings)
        return Result("vt.ohlcv.sync.v1", out, render.generic(out))
