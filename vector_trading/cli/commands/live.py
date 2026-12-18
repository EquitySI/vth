"""``live``: one-shot execution through the connector service (Spec 33 D12).

The command decides one bar and sends it; there is no loop and no scheduler. The connector
service owns the live guard, so this module contributes no switch of its own: ``--dry-run`` is
the default and ``--live`` clears it. The command is not registered in the desktop/gateway
allow-list; a live send runs on the machine that holds the credentials.

``live drift`` only reads: the account's order audit, its fill journal and the paper state
(``mode=ro``). It builds no connector service and calls no venue. Its ``--db`` names a file, so
only a person at the terminal may pass it.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import (
    EXIT_OK,
    EXIT_RETRY,
    EXIT_USER,
    Env,
    Result,
    cmd,
)

live_app = typer.Typer(help="One-shot live execution: one bar, one decision.", no_args_is_help=True)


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


def _text(data: dict[str, Any]) -> str:
    from vector_trading.cli import render

    limits = data["limits"]
    head = render.record(
        [
            ("bar", data["bar"]),
            ("strategy" if data["strategy"] else "alpha", data["alpha"]),
            ("account", data["account"]),
            ("mode", "dry run" if data["dry_run"] else "LIVE"),
            ("max order value", limits["max_order_value"]),
            ("max orders/bar", limits["max_orders_per_bar"]),
            ("environment", limits["environment"]),
            ("orders", f"{len(data['orders'])} reported, {len(data['rejected'])} rejected"),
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
        from vector_trading.services import live

        # Read (and caller-check) the risk file before any connector or order work starts.
        risk_config = c.read_mapping(env, risk, "--risk")
        data = _run(
            env,
            lambda service: live.run_live(
                env.settings,
                service=service,
                target=connector,
                alpha=alpha or "",
                dataset=dataset,
                profile=profile,
                strategy=strategy,
                params=c.parse_params(param),
                risk=risk_config,
                bar=_bar(bar),
                max_order_value=max_order_value,
                max_orders_per_bar=max_orders_per_bar,
                dry_run=dry_run,
            ),
        )
        codes = {str(error.get("code")) for error in data["errors"]}
        if codes & live.RETRYABLE:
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

    from vector_trading.cli.commands import live_slot

    live_slot.add(live_app)
    app.add_typer(live_app, name="live")
