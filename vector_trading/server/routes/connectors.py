"""The connectors HTTP API (Spec 33): a thin wrapper over ``ConnectorService``.

Success bodies are the dicts the service returns, the same ``data`` shapes the CLI prints. Errors
are raised as ``ConnectorError`` and rendered by ``server/errors.py``. The live guard lives in the
service; no route re-checks it. Secrets are write-only: a response never carries a field value.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from vector_trading.connectors import registry
from vector_trading.connectors.errors import ConnectorNotFound
from vector_trading.connectors.service import AccountRef, ConnectorService, utc_now
from vector_trading.server.caller import watch_caller
from vector_trading.server.context import Context, get_context
from vector_trading.services import connector_venues
from vector_trading.services.alert_check import connector_alerts
from vector_trading.services.alerts import AlertStore
from vector_trading.services.execution.profile_choice import single_order_checks

router = APIRouter(prefix="/connectors", tags=["connectors"])


def get_service(request: Request, ctx: Context = Depends(get_context)) -> ConnectorService:
    """The one service of the application; built on first use from the application home. A halt
    or a lost sign-in it meets is recorded as an alert of the home (Spec 30 section 14.5), for
    these routes and for the plugin broker reads, which share it."""
    service: ConnectorService | None = getattr(request.app.state, "connectors", None)
    if service is None:
        on_alert = connector_alerts(AlertStore(ctx.settings.db_path, utc_now))
        service = ConnectorService(ctx.settings.home, on_alert=on_alert)
        request.app.state.connectors = service
    return service


class AccountBody(BaseModel):
    """``POST /accounts``: the only place a secret value enters the API."""

    model_config = ConfigDict(extra="forbid")

    connector: str
    account: str
    environment: str = "SANDBOX"
    fields: dict[str, str] = Field(default_factory=dict, repr=False)
    max_order_value: str | None = None
    max_orders_per_day: int | None = None
    max_notional_per_day: str | None = None
    #: The currency of the three caps; a real order is sent only for a symbol quoted in it.
    caps_currency: str | None = None


class AuthBody(BaseModel):
    """``POST .../auth``: the answer to the pending step."""

    model_config = ConfigDict(extra="forbid")

    step_id: str | None = None
    fields: dict[str, str] = Field(default_factory=dict, repr=False)


class OrderBody(BaseModel):
    """``POST .../orders``: ``dry_run`` defaults to true; only an explicit false sends.

    ``reference_price`` is a floor on the value of a MARKET order: it can raise the value the
    service reads at the venue touch, never lower it.
    """

    model_config = ConfigDict(extra="forbid")

    order: dict[str, Any]
    dry_run: bool = True
    reference_price: str | None = None


def _target(connector: str, account: str) -> str:
    return AccountRef(connector, account).key


@router.get("")
def list_connectors() -> list[dict[str, Any]]:
    return connector_venues.with_owners(registry.describe_all())


@router.get("/venues")
async def list_venues(service: ConnectorService = Depends(get_service)) -> list[dict[str, Any]]:
    """The venues of the account center, as ``connectors venues`` gives them."""
    accounts = await run_in_threadpool(service.accounts)
    return connector_venues.venue_list(registry.describe_all(), accounts)


@router.get("/accounts")
async def list_accounts(
    service: ConnectorService = Depends(get_service),
) -> list[dict[str, Any]]:
    return await run_in_threadpool(service.accounts)


@router.post("/accounts")
async def put_account(
    body: AccountBody, service: ConnectorService = Depends(get_service)
) -> dict[str, Any]:
    """Create an account; an existing one is refused by the service ("remove it first")."""
    view = await run_in_threadpool(
        partial(
            service.add_account,
            _target(body.connector, body.account),
            environment=body.environment,
            fields=body.fields,
            max_order_value=body.max_order_value,
            max_orders_per_day=body.max_orders_per_day,
            max_notional_per_day=body.max_notional_per_day,
            caps_currency=body.caps_currency,
        )
    )
    return {"created": True, "account": view}


@router.delete("/accounts/{connector}/{account}")
async def delete_account(
    connector: str, account: str, service: ConnectorService = Depends(get_service)
) -> dict[str, Any]:
    return await service.remove_account(_target(connector, account))


@router.post("/accounts/{connector}/{account}/auth")
async def auth_step(
    connector: str,
    account: str,
    body: AuthBody,
    service: ConnectorService = Depends(get_service),
) -> dict[str, Any]:
    return await service.auth(_target(connector, account), body.fields)


@router.get("/accounts/{connector}/{account}/account")
async def account_snapshot(
    connector: str, account: str, service: ConnectorService = Depends(get_service)
) -> dict[str, Any]:
    return await service.account_snapshot(_target(connector, account))


@router.get("/accounts/{connector}/{account}/positions")
async def positions(
    connector: str, account: str, service: ConnectorService = Depends(get_service)
) -> list[dict[str, Any]]:
    snapshot = await service.account_snapshot(_target(connector, account))
    rows: list[dict[str, Any]] = snapshot["positions"]
    return rows


@router.get("/accounts/{connector}/{account}/instruments")
async def instruments(
    connector: str,
    account: str,
    search: str | None = Query(default=None),
    service: ConnectorService = Depends(get_service),
) -> list[dict[str, Any]]:
    rows = await service.instruments(_target(connector, account))
    if search:
        needle = search.casefold()
        rows = [row for row in rows if needle in str(row.get("symbol", "")).casefold()]
    return rows


@router.get("/accounts/{connector}/{account}/doctor")
async def doctor(
    connector: str, account: str, service: ConnectorService = Depends(get_service)
) -> list[dict[str, Any]]:
    return await service.doctor(_target(connector, account))


@router.post("/accounts/{connector}/{account}/orders")
async def submit_order(
    connector: str,
    account: str,
    body: OrderBody,
    request: Request,
    service: ConnectorService = Depends(get_service),
    ctx: Context = Depends(get_context),
) -> dict[str, Any]:
    """Submit; an order whose caller disconnects before it is sent is not sent (``CANCELLED``)."""
    async with watch_caller(request) as gone:
        result = await service.submit(
            _target(connector, account),
            body.order,
            dry_run=body.dry_run,
            reference_price=body.reference_price,
            abandoned=gone,
        )
    if body.dry_run:  # the ticket is a single order: it follows no execution profile
        more = await run_in_threadpool(single_order_checks, ctx.settings, result["key"])
        result["risk"]["checks"] += more
    return result


@router.get("/accounts/{connector}/{account}/orders")
async def list_orders(
    connector: str,
    account: str,
    open_only: bool = Query(default=False, alias="open"),
    service: ConnectorService = Depends(get_service),
) -> dict[str, Any]:
    """The CLI shape: ``{key, open_orders, history}``; ``open=true`` leaves ``history`` empty."""
    target = _target(connector, account)
    open_orders = await service.open_orders(target)
    history: list[dict[str, Any]] = (
        [] if open_only else await run_in_threadpool(service.audit(target).read)
    )
    return {"key": target, "open_orders": open_orders, "history": history}


@router.delete("/accounts/{connector}/{account}/orders/{client_order_id}")
async def cancel_order(
    connector: str,
    account: str,
    client_order_id: str,
    service: ConnectorService = Depends(get_service),
) -> dict[str, Any]:
    return await service.cancel(_target(connector, account), client_order_id)


@router.get("/accounts/{connector}/{account}/fills")
async def fills(
    connector: str,
    account: str,
    since: str | None = Query(default=None),
    service: ConnectorService = Depends(get_service),
) -> dict[str, Any]:
    return await service.fills(_target(connector, account), since or None)


# ``/connectors/{id}`` is registered last so it never shadows ``/connectors/accounts`` or
# ``/connectors/venues``.
@router.get("/{connector_id}")
def show_connector(connector_id: str) -> dict[str, Any]:
    known = {item["id"]: item for item in registry.describe_all()}
    found = known.get(connector_id)
    if found is None:
        raise ConnectorNotFound(connector_id, tuple(known))
    return found


__all__ = ["router"]
