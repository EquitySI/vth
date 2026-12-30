"""``connectors venues`` and ``connectors positions`` (Spec 28 section 4.2, Spec 33).

``venues`` lists the ten venues of the account center with their readiness, fields and owner
(``services/connector_venues.py``); it reads no network. ``positions`` reads every account's
snapshot, as ``connectors account`` does for one, and lists the positions by account or summed
by symbol and currency (``services/connector_positions.py``), with their mark, notional and
unrealized profit (``services/connector_figures.py``). An account the venue cannot answer for
is listed under ``errors`` and the others are still shown.

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

from typing import TYPE_CHECKING, Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands.connectors import _run, _service
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.connectors.service import ConnectorService

__all__ = ["add"]


def _venues_text(rows: list[dict[str, Any]]) -> str:
    return render.table(
        [
            {
                "venue": row["venue"],
                "name": row["name"],
                "tier": row["tier"],
                "readiness": row["readiness"],
                "accounts": row["accounts"],
                "detail": row["detail"] or "",
            }
            for row in rows
        ],
        [
            ("venue", "Venue", "l"),
            ("name", "Name", "l"),
            ("tier", "Tier", "l"),
            ("readiness", "Readiness", "l"),
            ("accounts", "Accounts", "r"),
            ("detail", "Detail", "l"),
        ],
    )


async def _snapshots(
    service: "ConnectorService",
) -> tuple[list[tuple[str, dict[str, Any]]], list[dict[str, Any]]]:
    from vector_trading.connectors.errors import ConnectorError
    from vector_trading.connectors.service import utc_now
    from vector_trading.services.connector_figures import read_account

    found: list[tuple[str, dict[str, Any]]] = []
    errors: list[dict[str, Any]] = []
    for view in service.accounts():
        key = str(view["key"])
        try:
            found.append((key, await read_account(service, key, utc_now)))
        except ConnectorError as exc:
            errors.append({"key": key, "code": exc.code, "message": str(exc)})
    return found, errors


def _positions_text(by: str, rows: list[dict[str, Any]], errors: list[dict[str, Any]]) -> str:
    first = [("account", "Account", "l")] if by == "account" else [("symbol", "Symbol", "l")]
    rest = [("symbol", "Symbol", "l")] if by == "account" else [("accounts", "Accounts", "l")]
    table = render.table(
        rows,
        [
            *first,
            *rest,
            ("currency", "Currency", "l"),
            ("qty", "Qty", "r"),
            ("avg_price", "Avg price", "r"),
            ("market_price", "Mark", "r"),
            ("market_value", "Value", "r"),
            ("unrealized_pnl", "Unrealized", "r"),
        ],
    )
    failed = render.table(
        errors, [("key", "Account", "l"), ("code", "Code", "l"), ("message", "Message", "l")]
    )
    return render.join(table, ("Not read\n" + failed) if errors else "")


def add(connectors_app: typer.Typer) -> None:
    @cmd(connectors_app, "venues", "vt.connectors.venues.v1", group="connectors")
    def connectors_venues(env: Env) -> Result:
        """The venues of the account center: readiness, fields, owner and accounts."""
        from vector_trading.connectors.registry import describe_all
        from vector_trading.services.connector_venues import venue_list

        rows = venue_list(describe_all(), _service(env).accounts())
        return Result("vt.connectors.venues.v1", {"venues": rows}, lambda: _venues_text(rows))

    @cmd(connectors_app, "positions", "vt.connectors.positions.v1", group="connectors")
    def connectors_positions(
        env: Env,
        by: Annotated[
            str, typer.Option("--by", help="account (one row each) or symbol (summed).")
        ] = "account",
    ) -> Result:
        """The positions of every account, by account or summed by symbol and currency."""
        from vector_trading.services import connector_positions

        if by not in connector_positions.BY:
            raise ConfigError("--by must be account or symbol.")
        found, errors = _run(env, _snapshots)
        rows = (
            connector_positions.by_account(found)
            if by == "account"
            else connector_positions.by_symbol(found)
        )
        data = {"by": by, "positions": rows, "errors": errors}
        return Result("vt.connectors.positions.v1", data, lambda: _positions_text(by, rows, errors))
