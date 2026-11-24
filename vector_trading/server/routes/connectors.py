"""The connectors HTTP API (Spec 33): a thin wrapper over ``ConnectorService``.

Success bodies are the dicts the service returns, the same ``data`` shapes the CLI prints. Errors
are raised as ``ConnectorError`` and rendered by ``server/errors.py``. The live guard lives in the
service; no route re-checks it. Secrets are write-only: a response never carries a field value.
"""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from vector_trading.connectors import registry
from vector_trading.connectors.errors import ConnectorNotFound
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.server.context import Context, get_context

router = APIRouter(prefix="/connectors", tags=["connectors"])

_create_lock = asyncio.Lock()


def get_service(request: Request, ctx: Context = Depends(get_context)) -> ConnectorService:
    """The one service of the application; built on first use from the application home."""
    service: ConnectorService | None = getattr(request.app.state, "connectors", None)
    if service is None:
        service = ConnectorService(ctx.settings.home)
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


class AuthBody(BaseModel):
    """``POST .../auth``: the answer to the pending step."""

    model_config = ConfigDict(extra="forbid")

    step_id: str | None = None
    fields: dict[str, str] = Field(default_factory=dict, repr=False)


class OrderBody(BaseModel):
    """``POST .../orders``: ``dry_run`` defaults to true; only an explicit false sends."""

    model_config = ConfigDict(extra="forbid")

    order: dict[str, Any]
    dry_run: bool = True
    reference_price: str | None = None


def _target(connector: str, account: str) -> str:
    return AccountRef(connector, account).key


@router.get("")
def list_connectors() -> list[dict[str, Any]]:
    return registry.describe_all()


@router.get("/accounts")
async def list_accounts(
    service: ConnectorService = Depends(get_service),
) -> list[dict[str, Any]]:
    return await run_in_threadpool(service.accounts)


@router.post("/accounts")
async def put_account(
    body: AccountBody, service: ConnectorService = Depends(get_service)
) -> dict[str, Any]:
    """Create an account, or update the fields and caps of an existing one."""
    target = _target(body.connector, body.account)
    # One writer at a time keeps the remove-then-add of an update atomic.
    async with _create_lock:
        ref = AccountRef.parse(target)
        existing = await run_in_threadpool(service.store.load, ref.connector, ref.account)
        caps: dict[str, Any] = {
            "max_order_value": body.max_order_value,
            "max_orders_per_day": body.max_orders_per_day,
            "max_notional_per_day": body.max_notional_per_day,
        }
        if existing is None:
            view = await run_in_threadpool(
                partial(
                    service.add_account,
                    target,
                    environment=body.environment,
                    fields=body.fields,
                    **caps,
                )
            )
            return {"created": True, "account": view}
        for name, kept in (
            ("max_order_value", existing.max_order_value),
            ("max_orders_per_day", existing.max_orders_per_day),
            ("max_notional_per_day", existing.max_notional_per_day),
        ):
            if caps[name] is None:
                caps[name] = kept
        merged = {**existing.fields, **body.fields}
        # The service has no in-place update: replace the account, and put the original back if
        # the new one is refused, so an update never loses an account.
        await service.remove_account(target)
        try:
            view = await run_in_threadpool(
                partial(
                    service.add_account,
                    target,
                    environment=body.environment,
                    fields=merged,
                    **caps,
                )
            )
        except BaseException:
            await run_in_threadpool(service.store.save, existing)
            raise
        return {"created": False, "account": view}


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
    service: ConnectorService = Depends(get_service),
) -> dict[str, Any]:
    return await service.submit(
        _target(connector, account),
        body.order,
        dry_run=body.dry_run,
        reference_price=body.reference_price,
    )


@router.get("/accounts/{connector}/{account}/orders")
async def list_orders(
    connector: str,
    account: str,
    open_only: bool = Query(default=True, alias="open"),
    service: ConnectorService = Depends(get_service),
) -> list[dict[str, Any]]:
    target = _target(connector, account)
    if open_only:
        return await service.open_orders(target)
    # The audit is the record of everything this machine sent; the venue lists only open orders.
    return await run_in_threadpool(service.audit(target).read)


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


# ``/connectors/{id}`` is registered last so it never shadows ``/connectors/accounts``.
@router.get("/{connector_id}")
def show_connector(connector_id: str) -> dict[str, Any]:
    known = {item["id"]: item for item in registry.describe_all()}
    found = known.get(connector_id)
    if found is None:
        raise ConnectorNotFound(connector_id, tuple(known))
    return found


__all__ = ["router"]
