"""``live``: one-shot execution and the live session through the connector service (Spec 33 D12).

``live run`` decides one bar and sends it; there is no loop and no scheduler. The connector
service owns the live guard, so this module contributes no switch of its own: ``--dry-run`` is
the default and ``--live`` clears it. ``live run`` is not registered in the desktop/gateway
allow-list; a live send runs on the machine that holds the credentials.

``live start`` runs the one-shot run on every new bar, on a demo account only
(``services.live_session``), in a process of its own (``services.live_process``) or, with
``--foreground``, in this one; ``live status`` and ``live stop`` read and end that session. The
service it gets is always in demo-only mode, whatever ``VT_DEMO_ONLY`` says.

``live drift`` only reads: the account's order audit, its fill journal and the paper state
(``mode=ro``). It builds no connector service and calls no venue. Its ``--db`` names a file, so
only a person at the terminal may pass it.
"""

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import (
    EXIT_CANCELLED,
    EXIT_OK,
    EXIT_RETRY,
    EXIT_USER,
    Env,
    Result,
    cmd,
)

live_app = typer.Typer(
    help="One-shot live execution, and live sessions on demo accounts.", no_args_is_help=True
)

Target = Annotated[str, typer.Argument(help="The account, written <connector>:<account>.")]
SessionDataset = Annotated[
    str | None,
    typer.Option(
        "--dataset", "-d", help="Needed with --alpha: the dataset its paper session followed."
    ),
]


def _bar(text: str | None, label: str = "--bar") -> datetime | None:
    """``--bar`` (or ``label``) as an aware UTC datetime; naive input is UTC."""
    from vector_trading.errors import ConfigError

    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConfigError(
            f"{label} '{text}' is not an ISO-8601 datetime. Example: 2024-01-11T00:00:00Z."
        ) from exc
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


_MODE = {"paper": "paper: no order is sent"}


def _profile_pairs(data: dict[str, Any]) -> list[tuple[str, Any]]:
    """The execution profile of a report or a session, when one counts."""
    told = data.get("execution_profile")
    if told is None:
        return []
    name = told["id"] + (f"@{told['version']}" if told["version"] else "")
    return [("execution profile", f"{name} (of the {told['from']})")]


def _text(data: dict[str, Any]) -> str:
    from vector_trading.cli import render

    limits = data["limits"]
    head = render.record(
        [
            ("bar", data["bar"]),
            ("strategy" if data["strategy"] else "alpha", data["alpha"]),
            ("account", data["account"]),
            ("mode", _MODE.get(data["run_mode"], "dry run") if data["dry_run"] else "LIVE"),
            ("max order value", limits["max_order_value"]),
            ("max orders/bar", limits["max_orders_per_bar"]),
            ("environment", limits["environment"]),
            ("orders", f"{len(data['orders'])} reported, {len(data['rejected'])} rejected"),
            *_profile_pairs(data),
        ]
    )
    orders = render.table(
        data["orders"],
        [
            ("symbol", "Symbol", "l"),
            ("side", "Side", "l"),
            ("qty", "Qty", "r"),
            ("status", "Status", "l"),
            ("duplicate", "Duplicate", "l"),
            ("client_order_id", "Client id", "l"),
        ],
    )
    rejected = render.table(
        [
            {
                "symbol": row["symbol"],
                "delta_qty": row["delta_qty"],
                "problems": "; ".join(p["message"] for p in row["problems"]),
            }
            for row in data["rejected"]
        ],
        [
            ("symbol", "Symbol", "l"),
            ("delta_qty", "Quantity", "r"),
            ("problems", "Reason", "l"),
        ],
    )
    errors = render.table(
        data["errors"],
        [
            ("code", "Code", "l"),
            ("client_order_id", "Client id", "l"),
            ("message", "Error", "l"),
        ],
    )
    blocks = [head, "Orders\n" + orders, "Rejected\n" + rejected]
    planned = [
        {"symbol": row["symbol"], "side": row["side"], **slice_}
        for row in data["orders"]
        for slice_ in row.get("schedule", ())
    ]
    if planned:
        columns = [("symbol", "Symbol", "l"), ("side", "Side", "l"), ("due_at", "Due", "l")]
        blocks.append("Schedule\n" + render.table(planned, [*columns, ("qty", "Qty", "r")]))
    if data["errors"]:
        blocks.append("Errors\n" + errors)
    if data["switch_deferred"]:
        blocks.append(
            "switch_deferred: the account has an open order, so its new version waits for a "
            "bar without one"
            + (f" ({data['strategy']['pending']} is next)." if data["strategy"] else ".")
        )
    if data["members"]:
        blocks.append(
            "Members\n"
            + render.table(
                [
                    {"alpha": m["alpha"], "weight": m["weight"], "targets": m["targets"]}
                    for m in data["members"]
                ],
                [("alpha", "Member", "l"), ("weight", "Weight", "r"), ("targets", "Targets", "l")],
            )
        )
    if data["dry_run"]:
        blocks.append("Dry run: nothing was sent. Add --live to send the orders.")
    return render.join(*blocks)


def _bps(value: float | None) -> str:
    return "unknown" if value is None else f"{value:+.2f}"


def _fill_lines(fills: dict[str, Any]) -> list[tuple[str, Any]]:
    """The fill metrics with their units, or ``unknown: <reason>``, then the fill state."""
    reasons = fills.get("reasons") or {}
    lines: list[tuple[str, Any]] = []
    for label, key, unit in (
        ("implementation shortfall", "implementation_shortfall_bps", "bps"),
        ("fill rate", "fill_rate", "%"),
        ("fee delta", "fee_delta", "bps"),
        ("tracking error", "tracking_error_bps", "bps"),
    ):
        value = fills[key]
        if value is None:
            why = reasons.get(key) or fills["reason"] or "unknown"
            lines.append((label, why if why.startswith("unknown") else f"unknown: {why}"))
        elif unit == "%":
            lines.append((label, f"{value * 100:.2f}%"))
        else:
            lines.append((label, f"{value:+.2f} bps"))
    if "read_through" not in fills:
        return lines
    state = fills["state"] if fills["reason"] is None else f"{fills['state']}: {fills['reason']}"
    lines += [
        ("fills", state),
        ("fills read through", fills["read_through"] or "never"),
        (
            "fill orders read",
            f"{fills['orders_read']} ({fills['orders_not_read']} not read)",
        ),
    ]
    if fills["next"]:
        lines.append(("next", fills["next"]))
    return lines


def _drift_text(data: dict[str, Any]) -> str:
    from vector_trading.cli import render

    summary = data["summary"]
    slippage = summary["arrival_slippage_bps"]
    latency = summary["latency"]
    outcomes = data["outcomes"]
    fills = data["fills"]
    head = render.record(
        [
            ("account", data["account"]),
            ("alert", f"{data['alert']['state']} (threshold {data['threshold_bps']} bps)"),
            ("orders", f"{summary['orders']} ({summary['sent']} sent)"),
            ("measured", slippage["measured"]),
            ("arrival slippage bps (weighted)", _bps(slippage["weighted_bps"])),
            ("arrival slippage bps (mean)", _bps(slippage["mean_bps"])),
            ("arrival slippage bps (worst)", _bps(slippage["worst_bps"])),
            (
                "submit latency ms (median/p95)",
                f"{latency['median_ms'] if latency['median_ms'] is not None else 'unknown'}"
                f" / {latency['p95_ms'] if latency['p95_ms'] is not None else 'unknown'}",
            ),
            ("submits", f"{outcomes['submits']} ({outcomes['dry_run']} dry run not counted)"),
            *_fill_lines(fills),
        ]
    )
    symbols = render.table(
        [
            {
                "symbol": row["symbol"],
                "orders": row["orders"],
                "measured": row["measured"],
                "weighted": _bps(row["weighted_bps"]),
                "worst": _bps(row["worst_bps"]),
                "alert": "unknown" if row["alert"] is None else ("ALERT" if row["alert"] else "ok"),
            }
            for row in data["symbols"]
        ],
        [
            ("symbol", "Symbol", "l"),
            ("orders", "Orders", "r"),
            ("measured", "Measured", "r"),
            ("weighted", "Weighted bps", "r"),
            ("worst", "Worst bps", "r"),
            ("alert", "Alert", "l"),
        ],
    )
    orders = render.table(
        [
            {
                "at": row["at"],
                "symbol": row["symbol"],
                "side": row["side"],
                "slippage": _bps(row["arrival_slippage_bps"]),
                "why": row["unknown_reason"] or "",
            }
            for row in data["orders"]
        ],
        [
            ("at", "At", "l"),
            ("symbol", "Symbol", "l"),
            ("side", "Side", "l"),
            ("slippage", "Arrival bps", "r"),
            ("why", "Unknown because", "l"),
        ],
    )
    blocks = [head, "Symbols\n" + symbols, "Orders\n" + orders]
    if data["notes"]:
        blocks.append("\n".join(data["notes"]))
    return render.join(*blocks)


def _bar_text(bar: dict[str, Any]) -> str:
    said = ": ".join(filter(None, (bar["reason"], bar.get("message"))))
    return f"{bar['at']} {bar['state']}" + (f", {said}" if said else "")


def _session_text(data: dict[str, Any]) -> str:
    from vector_trading.cli import render

    counts, bar, stop = data["counts"], data["bar"], data["stop"]
    pairs: list[tuple[str, Any]] = [
        ("account", data["account"]),
        ("state", data["state"] + (" (needs a restart)" if data["needs_restart"] else "")),
    ]
    if stop:
        pairs += [("reason", stop["message"]), ("code", stop["code"])]
    elif data["wait"]:
        pairs.append(("reason", data["wait"]["message"]))
    if data["session"]:
        pairs += [
            ("session", data["session"]),
            ("strategy" if data["strategy"] else "alpha", data["strategy"] or data["alpha"]),
            ("dataset", data["dataset"]),
            ("max order value", data["max_order_value"]),
            *_profile_pairs(data),
            ("evidence", data["evidence"]),
            ("started", f"{data['started_at']} by {data['started_by']}"),
            ("stopped", data["stopped_at"] or "-"),
            ("last look", data["checked_at"]),
            ("last bar", _bar_text(bar) if bar else "none yet"),
            ("bars", f"{counts['decided']} decided, {counts['skipped']} skipped, "
                     f"{counts['failed']} failed"),
            ("orders", f"{counts['orders']} sent, {counts['errors']} errors"),
        ]  # fmt: skip
    else:
        pairs += _profile_pairs(data)  # of a ``live run``
    if not data["runs"]:
        return render.record(pairs)
    columns = [
        ("symbol", "Symbol", "l"),
        ("side", "Side", "l"),
        ("filled_qty", "Filled", "r"),
        ("qty", "Qty", "r"),
        ("latest_end", "Latest end", "l"),
        ("waits", "Waits for", "l"),
    ]
    return render.join(render.record(pairs), "Runs\n" + render.table(data["runs"], columns))


def demo_service(settings: Any, actor: str = "live") -> Callable[[Callable[[], bool]], Any]:
    """Builds the service of a live session, and of a ``live run`` by an execution profile:
    demo-only mode always; ``actor`` is who its writes are for."""
    from vector_trading.cli.commands.connectors import _overrides
    from vector_trading.connectors.credentials import FileStore
    from vector_trading.connectors.service import ConnectorService, utc_now
    from vector_trading.services.alert_check import connector_alerts
    from vector_trading.services.alerts import AlertStore
    from vector_trading.services.live_session import SendGate

    home = Path(settings.home)
    on_alert = connector_alerts(AlertStore(settings.db_path, utc_now))
    overrides = _overrides()

    def connect(abandoned: Callable[[], bool]) -> ConnectorService:
        return ConnectorService(
            home,
            store=FileStore(home / "connectors", env=os.environ),
            overrides=overrides,
            abandoned=abandoned,
            on_alert=on_alert,
            actor=actor,
            demo_only=True,
            demo_transport=SendGate(abandoned),
        )

    return connect


def _orders_checked(env: Env, options: Any, connect: Any) -> list[str]:
    """``--orders-checked``: the word of a person at their own terminal, and of nobody else."""
    from vector_trading.cli.commands import bot_commands
    from vector_trading.services import live_session, live_wait

    if not bot_commands.typed_here("--orders-checked"):
        argv = ["live", "start", options.target, "--orders-checked"]
        raise bot_commands.terminal_refusal("live start --orders-checked", argv)
    live_session.check_options(options)
    ids = live_wait.orders_checked(env.settings, options.target, connect)
    return [f"settled by your word: {order_id}" for order_id in ids]


def add(app: typer.Typer) -> None:
    @cmd(live_app, "run", "vt.live.run.v1", group="live", gateway=False)
    def live_run(
        env: Env,
        connector: Annotated[
            str,
            typer.Option("--connector", help="The account, written <connector>:<account>."),
        ],
        alpha: c.Alpha = None,
        dataset: c.Dataset = None,
        bar: Annotated[
            str | None,
            typer.Option("--bar", help="Bar end to act on (ISO 8601 UTC); default: the newest."),
        ] = None,
        profile: Annotated[
            str | None,
            typer.Option("--profile", "-p", help="Market profile id (default: binance_spot)."),
        ] = None,
        param: c.Param = None,
        risk: c.RiskArg = None,
        max_order_value: Annotated[
            float | None,
            typer.Option(help="Largest value of one order: finite and > 0 (required)."),
        ] = None,
        max_orders_per_bar: Annotated[
            int, typer.Option(help="Most orders to send on this bar.")
        ] = 50,
        dry_run: Annotated[
            bool,
            typer.Option("--dry-run/--live", help="Dry run (default); --live sends the orders."),
        ] = True,
        strategy: Annotated[
            str | None,
            typer.Option(
                "--strategy",
                help="A strategy version, NAME@V, in place of --alpha: any version with "
                "--dry-run (a shadow run), only the account's own with --live.",
            ),
        ] = None,
    ) -> Result:
        """Decide one bar through the signal path and send it through the connector.

        An account that has a strategy version decides with it, and --alpha is refused."""
        # The connectors CLI owns the one service construction and cancel loop (it is the only
        # place that reads VT_CONNECTORS_*); the import is inside the call so ``vth --help``
        # does not load it. ``services.live`` pulls ``services.paper``/``_core`` the same way.
        from vector_trading.cli.commands.connectors import _run
        from vector_trading.connectors.service import AccountRef, utc_now
        from vector_trading.services import live, live_profile

        # Read (and caller-check) the risk file before any connector or order work starts.
        risk_config = c.read_mapping(env, risk, "--risk")
        asked: dict[str, Any] = {
            "alpha": alpha or "",
            "dataset": dataset,
            "profile": profile,
            "strategy": strategy,
            "params": c.parse_params(param),
            "risk": risk_config,
            "bar": _bar(bar),
            "max_order_value": max_order_value,
            "max_orders_per_bar": max_orders_per_bar,
        }
        key = AccountRef.parse(connector).key
        pick = live_profile.follows(env.settings, key, utc_now())
        if pick is not None and not dry_run:  # the orders are worked to their end
            data = live_profile.live_run(
                env.settings,
                demo_service(env.settings, env.actor),
                env.cancel,
                target=connector,
                gone=env.gone,
                clock=utc_now,
                **asked,
            )
        else:
            execution = None
            if pick is not None:
                execution = live_profile.Foreseen(env.settings, key, pick, utc_now)

            async def plain(service: Any) -> dict[str, Any]:
                if pick is None and not dry_run:  # never beside an order of a run by a profile
                    await live_profile.refuse_left(env.settings, service, key, utc_now)
                return await live.run_live(
                    env.settings,
                    service=service,
                    target=connector,
                    dry_run=dry_run,
                    execution=execution,
                    **asked,
                )

            data = _run(env, plain)
        codes = {str(error.get("code")) for error in data["errors"]}
        if codes == {"CANCELLED"}:
            code = EXIT_CANCELLED
        elif codes & live.RETRYABLE:
            code = EXIT_RETRY
        elif codes:
            code = EXIT_USER
        else:
            code = EXIT_OK
        return Result("vt.live.run.v1", data, _text(data), exit_code=code)

    @cmd(live_app, "drift", "vt.live.drift.v1", group="live")
    def live_drift(
        env: Env,
        target: Annotated[str, typer.Argument(help="The account, written <connector>:<account>.")],
        threshold_bps: Annotated[
            float,
            typer.Option(help="Weighted arrival slippage (bps) above which a symbol alerts."),
        ] = 25.0,
        since: Annotated[
            str | None,
            typer.Option("--since", help="Only orders at or after this time (ISO 8601 UTC)."),
        ] = None,
        limit: Annotated[int, typer.Option(help="Newest orders to list (1 to 500).")] = 50,
        db: Annotated[
            str | None,
            typer.Option(
                "--db", help="Paper state file (default: <data dir>/paper.sqlite3); read only."
            ),
        ] = None,
    ) -> Result:
        """Read-only drift of one account: decision price against the venue quote at submit."""
        from vector_trading.services import drift

        paper_db = env.settings.data_dir / "paper.sqlite3"
        if db is not None:
            c.local_file(db, "--db", "PATH", "Leave --db out to read the default paper state.")
            paper_db = Path(db)
        data = drift.drift_report(
            env.settings.home,
            target,
            paper_db=paper_db,
            threshold_bps=threshold_bps,
            since=_bar(since, "--since"),
            limit=limit,
            settings=env.settings,
        )
        return Result("vt.live.drift.v1", data, _drift_text(data))

    @cmd(live_app, "start", "vt.live.session.v1", group="live", stream=True)
    def live_start(
        env: Env,
        target: Target,
        alpha: c.Alpha = None,
        dataset: SessionDataset = None,
        max_order_value: Annotated[
            float | None,
            typer.Option(help="Largest value of one order: finite and > 0 (required)."),
        ] = None,
        max_orders_per_bar: Annotated[int, typer.Option(help="Most orders to send on a bar.")] = 50,
        poll: Annotated[float, typer.Option(help="Seconds between two looks for a new bar.")] = 5.0,
        foreground: Annotated[
            bool,
            typer.Option("--foreground", help="Run it in this command and stream its events."),
        ] = False,
        orders_checked: Annotated[
            bool,
            typer.Option(
                "--orders-checked",
                help="You looked at the venue: settle each order without a known result by your "
                "word. Only for a person at a terminal.",
            ),
        ] = False,
    ) -> Result:
        """Trade a demo account on every new bar until stopped (demo accounts only).

        The session runs in a process of its own and goes on when this command, the chat or the
        terminal ends. It runs the account's strategy version, or --alpha with the settings of its
        paper session. The dataset is kept current by `vth data follow`."""
        from vector_trading.services import live_process, live_session

        if foreground and env.actor.startswith("bot:"):  # it would end with the bot's turn
            from vector_trading.services.bots.scopes import bot_forbidden

            raise bot_forbidden(env.actor[4:], "live start", "option", option="--foreground")
        if foreground and os.environ.get(live_process.MARK):  # the process, in the packaged app
            raise typer.Exit(live_process.main([target]))
        options = live_session.Options(
            target=target,
            max_order_value=max_order_value,
            alpha=alpha,
            dataset=dataset,
            max_orders_per_bar=max_orders_per_bar,
            poll=poll,
        )
        connect = demo_service(env.settings)
        warnings = _orders_checked(env, options, connect) if orders_checked else []
        if not foreground:
            data = live_process.start(
                env.settings, options, connect, cancel=env.cancel, actor=env.actor
            )
            said = live_process.no_feed(env.settings, data["dataset"])
            warnings += [] if said is None else [said]
            return Result("vt.live.session.v1", data, _session_text(data), warnings=warnings)

        def emit(name: str, payload: dict[str, Any]) -> None:
            if env.mode == "text":
                bar = payload["bar"]
                last = f"bar {bar['at']} {bar['state']}" if bar else ""
                env.notice(f"{name}  {payload['account']}  {last}".rstrip())
            else:
                env.event(name, **payload)

        data = live_process.foreground(
            env.settings,
            options,
            connect,
            cancel=env.cancel,
            emit=emit,
            actor=env.actor,
            gone=env.gone,
        )
        asked = (data["stop"] or {}).get("code") == live_session.STOPPED
        code = EXIT_OK if asked else EXIT_USER
        text = _session_text(data)
        return Result("vt.live.session.v1", data, text, exit_code=code, warnings=warnings)

    @cmd(live_app, "status", "vt.live.session.v1", group="live")
    def live_status(env: Env, target: Target) -> Result:
        """The live session of a demo account: running, stopped and why, its last bar."""
        from vector_trading.services import live_session

        data = live_session.status(env.settings, target)
        return Result("vt.live.session.v1", data, _session_text(data))

    @cmd(live_app, "stop", "vt.live.session.v1", group="live")
    def live_stop(env: Env, target: Target) -> Result:
        """Stop the live session of an account; nothing more is sent from then on."""
        from vector_trading.services import live_process

        data = live_process.stop(env.settings, target, actor=env.actor)
        return Result("vt.live.session.v1", data, _session_text(data))

    from vector_trading.cli.commands import live_slot

    live_slot.add(live_app)
    app.add_typer(live_app, name="live")
