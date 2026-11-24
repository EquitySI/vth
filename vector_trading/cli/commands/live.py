"""``live``: one-shot execution through the connector service (Spec 33 D12).

The command decides one bar and sends it; there is no loop and no scheduler. The connector
service owns the live guard, so this module contributes no switch of its own: ``--dry-run`` is
the default and ``--live`` clears it. The command is not registered in the desktop/gateway
allow-list; a live send runs on the machine that holds the credentials.
"""

from datetime import UTC, datetime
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


def _bar(text: str | None) -> datetime | None:
    """``--bar`` as an aware UTC datetime; naive input is UTC."""
    from vector_trading.errors import ConfigError

    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConfigError(
            f"--bar '{text}' is not an ISO-8601 datetime. Example: 2024-01-11T00:00:00Z."
        ) from exc
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _text(data: dict[str, Any]) -> str:
    from vector_trading.cli import render

    limits = data["limits"]
    head = render.record(
        [
            ("bar", data["bar"]),
            ("alpha", data["alpha"]),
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
    if data["dry_run"]:
        blocks.append("Dry run: nothing was sent. Add --live to send the orders.")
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
        profile: c.Profile = "binance_spot",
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
    ) -> Result:
        """Decide one bar through the signal path and send it through the connector."""
        # The connectors CLI owns the one service construction and cancel loop (it is the only
        # place that reads VT_CONNECTORS_*); the import is inside the call so ``pbt --help``
        # does not load it. ``services.live`` pulls ``services.paper``/``_core`` the same way.
        from vector_trading.cli.commands.connectors import _run
        from vector_trading.services import live

        data = _run(
            env,
            lambda service: live.run_live(
                env.settings,
                service=service,
                target=connector,
                alpha=alpha or "",
                dataset=dataset,
                profile=profile,
                params=c.parse_params(param),
                risk=c.read_mapping(env, risk, "--risk"),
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

    app.add_typer(live_app, name="live")
