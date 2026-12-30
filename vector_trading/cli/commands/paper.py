"""``paper`` (paper trading) and ``signal`` (one-shot targets): Spec 28 section 4.2."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import metrics_line, render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands.backtests import members_text, refuse_with_strategy
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

paper_app = typer.Typer(help="Paper trading on the simulated account.", no_args_is_help=True)

Db = Annotated[
    str | None,
    typer.Option(
        "--db",
        help="State file (default: <data dir>/paper.sqlite3); a path on your own terminal only.",
    ),
]


def _named_db(db: str | None) -> Path | None:
    """The ``--db`` file, only on a local call (``common.local_file``); None for the default."""
    if db is None:
        return None
    c.local_file(db, "--db", "PATH", "Leave --db out to use the default state file.")
    return Path(db)


def _db(env: Env, db: str | None) -> Path:
    from vector_trading.services import paper

    return _named_db(db) or paper.default_db(env.settings)


def _day(text: str | None) -> datetime | None:
    if not text:
        return None
    from vector_trading.services.sources.base import parse_day

    return parse_day(text, datetime.now(UTC))


def _status_text(data: dict[str, Any]) -> str:
    session = data.get("session") or {}
    metrics = data["metrics"]
    head = render.record(
        [
            ("session", session.get("id")),
            ("strategy" if session.get("strategy") else "alpha", session.get("alpha")),
            ("profile", session.get("profile")),
            ("feed", session.get("feed")),
            ("state", data["control_state"] + (" (STOP file)" if data["stop_file"] else "")),
            ("last bar", data["last_bar"]),
            ("equity", render.money(data["equity"])),
            ("cash", render.money(data["cash"])),
            ("drawdown", render.pct(data["drawdown"], signed=False)),
            ("metrics", metrics_line.text(metrics) if metrics else None),
            ("bars/fills", f"{data['counts']['bars']} / {data['counts']['fills']}"),
        ]
    )
    positions = render.table(
        data["positions"],
        [
            ("symbol", "Symbol", "l"),
            ("qty", "Qty", "r"),
            ("avg_price", "Avg price", "r"),
            ("market_value", "Value", "r"),
        ],
    )
    events = render.table(
        [{"at": e["at"], "code": e["code"]} for e in data["events"]],
        [("at", "At", "l"), ("code", "Event", "l")],
    )
    members = members_text(data) if data["members"] else ""
    return render.join(head, members, "Positions\n" + positions, "Recent events\n" + events)


def evidence_text(shown: dict[str, Any]) -> str:
    """What a paper start of a version prints before it starts: the ``reproducible`` gate, the
    out-of-sample, in-sample and equal-weight blocks and every warning."""
    from vector_trading.cli.commands.strategies import _blocks_text, _warnings_text

    ref = f"{shown['strategy']['name']}@{shown['strategy']['version']}"
    return render.join(
        render.record([("version", ref), ("reproducible", shown["reproducible"])]),
        _blocks_text(shown["metrics"]),
        _warnings_text(shown["warnings"]) or "Warnings: none",
    )


def add(app: typer.Typer) -> None:
    app.add_typer(paper_app, name="paper")

    @cmd(paper_app, "start", "vt.paper.start.v1", group="paper", stream=True)
    def paper_start(
        env: Env,
        alpha: c.Alpha = None,
        feed: Annotated[
            str,
            typer.Option(
                help="dataset:ID (replay) or dataset:ID:follow (kept current by data live)."
            ),
        ] = "",
        profile: Annotated[
            str | None,
            typer.Option("--profile", "-p", help="Market profile id (default: binance_spot)."),
        ] = None,
        param: c.Param = None,
        start: Annotated[str | None, typer.Option("--from", help="Trade from this bar on.")] = None,
        symbols: c.Symbols = None,
        config: c.Config = None,
        risk: c.RiskArg = None,
        sectors: c.Sectors = None,
        initial_cash: c.InitialCash = None,
        max_order_value: Annotated[
            float | None, typer.Option(help="Largest value of one order (required).")
        ] = None,
        max_orders_per_bar: int = 50,
        poll: Annotated[float, typer.Option(help="Seconds between polls when following.")] = 5.0,
        buffer_bars: int = 1000,
        new_session: Annotated[
            bool,
            typer.Option("--new-session", help="Archive an existing state file and its STOP file."),
        ] = False,
        db: Db = None,
        position_mode: c.PositionMode = None,
        max_gross_leverage: c.MaxGross = None,
        max_asset_weight: c.MaxAsset = None,
        stop_loss: c.StopLoss = None,
        take_profit: c.TakeProfit = None,
        trailing_stop: c.Trailing = None,
        stop_execution: c.StopExec = None,
        max_drawdown: c.MaxDd = None,
        daily_loss: c.DailyLoss = None,
        strategy: Annotated[
            str | None,
            typer.Option(
                "--strategy",
                help="A saved strategy version, NAME@V, in place of --alpha, under its own "
                "profile and settings.",
            ),
        ] = None,
    ) -> Result:
        """Run the alpha on closed bars against the simulated account until stopped."""
        from vector_trading.services import paper, profiles

        flags = {k: v for k, v in locals().items() if k in c._RISK_FLAGS}
        # The profile first, as the run resolves it before it opens the state file; then the
        # caller check of --db, before any feed starts.
        if strategy is None:
            profile = profile or "binance_spot"
            profiles.get_profile(env.settings, profile, use="paper trading")
        else:
            refuse_with_strategy(
                {
                    "--alpha": alpha,
                    "--profile": profile,
                    "--param": param,
                    "--symbols": symbols,
                    "--config": config,
                    "--risk": risk,
                    "--sectors": sectors,
                    **{f"--{k.replace('_', '-')}": v for k, v in flags.items()},
                }
            )
            alpha = strategy
        state_db = _named_db(db)
        kind, _, rest = feed.partition(":")
        live_spec = None
        if kind == "live":
            live_spec = paper.parse_live_feed(rest)
            dataset, mode = live_spec["dataset_id"], "follow"
        else:
            dataset, _, mode = rest.partition(":")
        if kind not in ("dataset", "live") or not dataset:
            raise ConfigError(
                "--feed must look like dataset:ID (replay), dataset:ID:follow (a dataset kept "
                "current by `vth data live ID`) or live:SOURCE:MARKET:SYMBOLS[:INTERVAL] "
                "(downloads the recent history and follows the source)."
            )
        request = c.run_request(
            env,
            alpha=alpha,
            source=None,
            dataset=dataset,
            profile=profile or "",
            param=param,
            start=None,
            end=None,
            symbols=symbols,
            config=config,
            risk=risk,
            sectors=sectors,
            initial_cash=initial_cash,
            flags=flags,
        )
        opts = paper.PaperOptions(
            alpha=str(alpha),
            dataset=dataset,
            profile=profile,
            params=request["params"],
            config=request["config"],
            risk=request["risk"],
            sectors=request.get("sectors"),
            start=_day(start),
            follow=mode == "follow",
            poll=poll,
            symbols=c.csv(symbols),
            max_order_value=max_order_value,
            max_orders_per_bar=max_orders_per_bar,
            buffer_bars=buffer_bars,
            new_session=new_session,
            db=state_db,
            realtime=mode == "follow",
            strategy=strategy,
        )
        source = paper.DatasetFeed(
            env.settings, dataset, opts.symbols, opts.start, opts.follow, poll
        )

        def emit(kind_: str, payload: dict[str, Any]) -> None:
            if env.mode == "text":
                typer.echo(f"{kind_}  {_line(payload)}")
            else:
                env.event(kind_, **payload)

        if strategy is not None:
            from vector_trading.services.strategies import evidence

            shown = evidence.before_paper(env.settings, strategy)
            if env.mode == "text":
                typer.echo(evidence_text(shown))
            else:
                env.event("evidence", **shown)
        stop_live = None
        if live_spec is not None:
            stop_live = paper.start_live_feed(env.settings, live_spec, env.http(), env.notice, poll)
        try:
            summary = paper.run_paper(env.settings, opts, source, env.cancel, emit)
        finally:
            if stop_live is not None:
                stop_live()
        pairs = [(k, v) for k, v in summary.items() if not isinstance(v, dict | list)]
        return Result("vt.paper.start.v1", summary, render.record(pairs))

    @cmd(paper_app, "status", "vt.paper.status.v1", group="paper")
    def paper_status(env: Env, db: Db = None) -> Result:
        """The session, control state, equity, positions and recent events."""
        from vector_trading.services import paper

        data = paper.status(_db(env, db))
        return Result("vt.paper.status.v1", data, _status_text(data))

    @cmd(paper_app, "pause", "vt.paper.control.v1", group="paper")
    def paper_pause(env: Env, db: Db = None) -> Result:
        """Stop deciding and trading until resumed."""
        from vector_trading.services import paper

        data = paper.set_control(_db(env, db), "paused")
        return Result("vt.paper.control.v1", data, "Paused.")

    @cmd(paper_app, "resume", "vt.paper.control.v1", group="paper")
    def paper_resume(
        env: Env,
        clear_breaker: Annotated[
            bool, typer.Option("--clear-breaker", help="Also clear a drawdown halt.")
        ] = False,
        db: Db = None,
    ) -> Result:
        """Continue after a pause."""
        from vector_trading.services import paper

        data = paper.set_control(_db(env, db), "running", clear_breaker=clear_breaker)
        return Result("vt.paper.control.v1", data, "Running.")

    @cmd(paper_app, "stop", "vt.paper.control.v1", group="paper")
    def paper_stop(
        env: Env,
        flatten: Annotated[
            bool, typer.Option("--flatten", help="Close all positions first.")
        ] = False,
        db: Db = None,
    ) -> Result:
        """End the session (the running process stops on its next bar)."""
        from vector_trading.services import paper

        data = paper.set_control(_db(env, db), "stopped", flatten=flatten)
        warning = data.pop("warning", None)
        return Result(
            "vt.paper.control.v1",
            data,
            "Stop requested" + (" (flatten)." if flatten else "."),
            warnings=[warning] if warning else [],
        )

    @cmd(paper_app, "table", "vt.paper.table.v1", group="paper")
    def paper_table(
        env: Env,
        name: Annotated[str, typer.Argument(help="equity, fills, decisions or events.")],
        limit: int = 50,
        db: Db = None,
    ) -> Result:
        """The latest rows of a session table."""
        from vector_trading.services import paper

        table = paper.read_table(_db(env, db), name, limit)
        rows = [dict(zip(table, vals, strict=True)) for vals in zip(*table.values(), strict=True)]
        text = render.table(rows, [(k, k, "l") for k in table])
        return Result("vt.paper.table.v1", {"name": name, "columns": table}, text)

    @cmd(app, "signal", "vt.signal.v1")
    def signal(
        env: Env,
        alpha: c.Alpha = None,
        dataset: c.Dataset = None,
        profile: c.Profile = "binance_spot",
        param: c.Param = None,
        cash: Annotated[float, typer.Option(help="Account cash.")] = 10_000.0,
        holdings: Annotated[
            str | None,
            typer.Option(help="CSV with symbol,qty[,avg_price]; a path, @file or - for stdin."),
        ] = None,
        risk: c.RiskArg = None,
    ) -> Result:
        """Target weights and order intents for the latest bar of a dataset."""
        from vector_trading.services import paper

        result = paper.signal_bar(
            env.settings,
            alpha=alpha,
            dataset=dataset,
            profile=profile,
            params=c.parse_params(param),
            cash=cash,
            holdings=_read_holdings(env, holdings),
            risk=c.read_mapping(env, risk, "--risk"),
        )
        data = result.to_dict()
        text = render.join(
            f"{result.alpha} at {data['datetime']}",
            render.table(
                data["targets"],
                [
                    ("symbol", "Symbol", "l"),
                    ("raw_weight", "Raw", "r"),
                    ("target_weight", "Target", "r"),
                    ("rule", "Rule", "l"),
                ],
            ),
            "Orders\n"
            + render.table(
                data["intents"],
                [
                    ("symbol", "Symbol", "l"),
                    ("delta_qty", "Quantity", "r"),
                    ("reason", "Reason", "l"),
                ],
            ),
        )
        return Result("vt.signal.v1", data, text)


def _read_holdings(env: Env, source: str | None) -> dict[str, tuple[float, float | None]]:
    """``symbol,qty[,avg_price]`` rows; a missing average price uses the bar's close."""
    if source is None:
        return {}
    import csv
    import io

    if source == "-":
        text = env.stdin_text()
    else:
        c.local_file(source, "--holdings", "PATH", "Pass the holdings as - on standard input.")
        path = source[1:] if source.startswith("@") else source
        try:
            text = Path(path).read_text()
        except OSError as exc:
            raise ConfigError(f"cannot read {path}: {exc}") from exc
    held: dict[str, tuple[float, float | None]] = {}
    for row in csv.reader(io.StringIO(text)):
        if not row or row[0].strip().lower() in ("symbol", ""):
            continue
        try:
            symbol, qty = row[0].strip(), float(row[1])
            price = float(row[2]) if len(row) > 2 and row[2].strip() else None
        except (ValueError, IndexError) as exc:
            raise ConfigError(
                f"holdings row {row} must be symbol,qty[,avg_price] ({exc})."
            ) from exc
        held[symbol] = (qty, price)
    return held


def _line(payload: dict[str, Any]) -> str:
    keys = ("datetime", "equity", "trades", "message", "code")
    return "  ".join(f"{k}={payload[k]}" for k in keys if k in payload)
