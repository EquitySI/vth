"""One-shot live execution: one bar, one decision, no loop (Spec 33 D12).

``pbt live run`` decides one closed bar through :func:`vector_trading.services.paper.signal_bar`,
the same path as ``pbt signal``. It seeds the Rust ``Simulator`` with the connector's actual cash
and positions, so the intents are computed against the account that will receive them; the
simulator's ``max_order_value`` and ``max_orders_per_bar`` limits are the Spec 15 section 7
checks, not a Python copy. Every ``Simulator.pending()`` intent is then re-checked against the
connector's normalized instrument constraints (D10) and submitted through
``ConnectorService.submit``, which owns the live guard, the caps and the audit (D8).

There is no loop and no scheduler. ``client_order_id`` is
``<connector>-<account>-<bar_epoch>-<symbol>-<n>``, so a second run on one bar repeats the same
ids and the venue (or the persistent fake) answers ``duplicate: true``. A real run stops sending
after the first connector error; the error stays in the report and in the audit.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from vector_trading import _core
from vector_trading.connectors.errors import (
    AccountHalted,
    ConnectorConfigError,
    ConnectorError,
)
from vector_trading.connectors.models import Constraints, OrderRequest, OrderType, Side
from vector_trading.connectors.service import AccountRef, ConnectorService, utc_now
from vector_trading.errors import ConfigError
from vector_trading.services.paper import _iso, signal_bar
from vector_trading.services.settings import Settings

__all__ = ["client_order_id", "run_live"]

#: A real run has no autopilot: this many orders at most for the default bar.
DEFAULT_MAX_ORDERS_PER_BAR = 50

#: Error codes an agent may retry after reconciling (Spec 33 C6).
RETRYABLE = frozenset({"VENUE_UNAVAILABLE", "CONNECTOR_RATE_LIMITED", "ORDER_UNKNOWN"})


def client_order_id(reference: AccountRef, bar: datetime, symbol: str, index: int) -> str:
    """The deterministic ``<connector>-<account>-<bar_epoch>-<symbol>-<n>`` id of one intent."""
    return f"{reference.connector}-{reference.account}-{int(bar.timestamp())}-{symbol}-{index}"


def _constraints(listed: list[dict[str, Any]]) -> dict[str, Constraints]:
    """The connector's advertised instruments as the constraint objects it checks against."""
    out: dict[str, Constraints] = {}
    for item in listed:
        try:
            out[str(item["symbol"])] = Constraints(
                symbol=str(item["symbol"]),
                tick_size=Decimal(str(item["tick_size"])),
                step_size=Decimal(str(item["step_size"])),
                min_qty=Decimal(str(item["min_qty"])),
                max_qty=Decimal(str(item["max_qty"])),
                min_notional=Decimal(str(item["min_notional"])),
            )
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ConfigError(
                f"the connector returned an invalid instrument ({exc}). "
                "Run 'pbt connectors doctor' and update the connector."
            ) from exc
    return out


def _account(
    snapshot: Mapping[str, Any],
) -> tuple[float, dict[str, tuple[float, float]]]:
    """The cash and signed positions the simulator must start from."""
    try:
        cash = float(Decimal(str(snapshot["cash"])))
        holdings = {
            str(position["symbol"]): (
                float(Decimal(str(position["qty"]))),
                float(Decimal(str(position["avg_price"]))),
            )
            for position in snapshot["positions"]
        }
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ConfigError(
            f"the connector's account snapshot is incomplete ({exc}). "
            "Run 'pbt connectors account <id>:<account>' first."
        ) from exc
    return cash, holdings


def _guard_view(view: Mapping[str, Any], target: str, dry_run: bool) -> None:
    """Refuse before deciding targets when a real submit cannot pass the service guard.

    The service checks all of this again at send time; this early refusal only turns a
    guaranteed per-order failure into one clear error. It adds no switch of its own.
    """
    if view.get("halted"):
        raise AccountHalted(
            f"account '{target}' is halted. Run 'pbt connectors resume {target}' first.",
            reason="halt",
        )
    if dry_run:
        return
    if view.get("environment") == "LIVE" and not view.get("live_enabled"):
        raise ConnectorConfigError(
            f"account '{target}' is LIVE and not enabled. Run 'pbt connectors enable {target} "
            "--max-order-value N' to allow real orders.",
            field="live_enabled",
        )
    if view.get("max_order_value") is None:
        raise ConnectorConfigError(
            f"account '{target}' has no max_order_value; a real order needs a cap. Run "
            f"'pbt connectors enable {target} --max-order-value N'.",
            field="max_order_value",
        )


async def run_live(
    settings: Settings,
    *,
    service: ConnectorService,
    target: str,
    alpha: str,
    dataset: str | None,
    max_order_value: float | None,
    profile: str = "binance_spot",
    params: Mapping[str, Any] | None = None,
    risk: Mapping[str, Any] | None = None,
    bar: datetime | None = None,
    max_orders_per_bar: int = DEFAULT_MAX_ORDERS_PER_BAR,
    dry_run: bool = True,
    clock: Callable[[], datetime] = utc_now,
) -> dict[str, Any]:
    """Decide one bar and send it through the connector service; return ``vt.live.run.v1``."""
    if max_order_value is None or max_order_value <= 0:
        raise ConfigError(
            "live run needs --max-order-value: the largest value of one order. "
            "Example: --max-order-value 1000."
        )
    if max_orders_per_bar < 1:
        raise ConfigError("--max-orders-per-bar must be at least 1.")
    reference = AccountRef.parse(target)
    view = service.get_account(reference.key)
    _guard_view(view, reference.key, dry_run)
    snapshot = await service.account_snapshot(reference.key)
    cash, holdings = _account(snapshot)
    signal = signal_bar(
        settings,
        alpha=alpha,
        dataset=dataset,
        profile=profile,
        params=params,
        cash=cash,
        holdings=holdings,
        risk=risk,
        bar=bar,
        max_order_value=max_order_value,
        max_orders_per_bar=max_orders_per_bar,
    )
    if bar is not None:
        interval = int(_core.panel_seconds(signal.interval))
        age = signal.latest - signal.bar_end
        if age > timedelta(seconds=2 * interval):
            raise ConfigError(
                f"bar {_iso(signal.bar_end)} is older than the newest bar {_iso(signal.latest)} "
                f"by more than 2 x {signal.interval}. A live run acts on the newest bar; "
                "refresh the dataset instead of replaying it."
            )
    constraints = _constraints(await service.instruments(reference.key))
    intents: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    accepted: list[tuple[OrderRequest, Decimal | None]] = []
    for index, intent in enumerate(signal.intents, start=1):
        symbol = str(intent["symbol"])
        delta = float(intent["delta_qty"])
        order_id = client_order_id(reference, signal.bar_end, symbol, index)
        row = {
            "client_order_id": order_id,
            "symbol": symbol,
            "delta_qty": delta,
            "reason": str(intent.get("reason", "")),
        }
        intents.append(row)
        if symbol not in constraints:
            rejected.append(
                {
                    **row,
                    "problems": [
                        {
                            "field": "symbol",
                            "message": (
                                f"'{symbol}' is not listed by connector '{reference.connector}'."
                            ),
                        }
                    ],
                }
            )
            continue
        close = signal.closes.get(symbol)
        request = OrderRequest(
            client_order_id=order_id,
            symbol=symbol,
            side=Side.BUY if delta > 0 else Side.SELL,
            type=OrderType.MARKET,
            qty=Decimal(str(abs(delta))),
            note=str(intent.get("reason", "")),
        )
        problems = [
            problem
            for violation in constraints[symbol].ok(
                request, market_price=None if close is None else Decimal(str(close))
            )
            for problem in violation.problems
        ]
        if problems:
            rejected.append({**row, "problems": problems})
            continue
        accepted.append((request, None if close is None else Decimal(str(close))))
    orders: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for request, price in accepted:
        try:
            outcome = await service.submit(
                reference.key, request, dry_run=dry_run, reference_price=price
            )
        except ConnectorError as error:
            errors.append(
                {
                    "client_order_id": request.client_order_id,
                    "code": error.code,
                    "message": str(error),
                    "details": error.details,
                }
            )
            if not dry_run:
                break
            continue
        row = request.to_dict()
        row["checks"] = outcome["risk"]["checks"]
        if dry_run:
            row.update(
                {
                    "dry_run": True,
                    "would_submit": bool(outcome["would_submit"]),
                    "problems": outcome["problems"],
                    "duplicate": None,
                }
            )
        else:
            ack = outcome["ack"]
            row.update(
                {
                    "dry_run": False,
                    "status": ack["status"],
                    "venue_order_id": ack["venue_order_id"],
                    "warnings": ack["warnings"],
                    "duplicate": bool(ack["duplicate"]),
                }
            )
        orders.append(row)
    return {
        "bar": _iso(signal.bar_end),
        "alpha": signal.alpha,
        "account": reference.key,
        "dry_run": dry_run,
        "limits": {
            "max_order_value": max_order_value,
            "max_orders_per_bar": max_orders_per_bar,
            "environment": view.get("environment"),
            "live_enabled": bool(view.get("live_enabled")),
            "account_max_order_value": view.get("max_order_value"),
            "max_orders_per_day": view.get("max_orders_per_day"),
            "max_notional_per_day": view.get("max_notional_per_day"),
        },
        "intents": intents,
        "accepted": [request.to_dict() for request, _ in accepted],
        "rejected": rejected,
        "orders": orders,
        "errors": errors,
        "at": _iso(clock()),
    }
