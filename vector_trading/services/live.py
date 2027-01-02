"""One-shot live execution: one bar, one decision, no loop (Spec 33 D12).

``vth live run`` decides one closed bar through :func:`vector_trading.services.paper.signal_bar`,
the same path as ``vth signal``. It seeds the Rust ``Simulator`` with the connector's actual cash
and positions, so the intents are computed against the account that will receive them; the
simulator's ``max_order_value`` and ``max_orders_per_bar`` limits are the Spec 15 section 7
checks, not a Python copy. Every ``Simulator.pending()`` intent is then re-checked against the
connector's normalized instrument constraints (D10) and submitted through
``ConnectorService.submit``, which owns the live guard, the caps and the audit (D8). The run hands
its ``max_order_value`` over with each order: the service compares it at the order's own price
(CAP-R5), and ``live_orders.hand_over`` cuts a MARKET order that is above it (CAP-R6).

This module does not repeat the D8 guard: the halt file, ``live_enabled``, the account caps and
the daily caps are decided by the service at submit time, and a refused submit is reported in
``errors``. The only checks here are the command's own. A run acts on a bar within
``2 x interval`` of the clock; the run's own sizing and local notional checks use the decision
bar's close, which the report records as ``reference_price``. The service values each MARKET
order at the venue touch, with that close only as a floor, and the report's ``order_value`` is
the service's value. An order with no usable touch is refused and stops a real run. A venue fill
can differ from either.

On a venue without MARKET orders a live session passes ``order_style="limit_at_close"``: each
intent is then a LIMIT day order at the close of the decision bar (``services.live_orders``,
LIV-R21). Nothing else passes it, and ``live run`` keeps its MARKET orders (LIV-R23).

A bar of a symbol with a bad price (NaN, infinite, zero or negative) is no decision price: the
symbol counts as without a bar, the others are decided as on a bar without it, and a row of
``rejected`` with the reason ``BAD_PRICE`` names the price.

An account whose assignment is on paper sends no order, whatever the caller asks: every submit is
a dry run and the decision is stored as one (Spec 40 section 10.6, LIV-R25).

There is no loop and no scheduler. ``client_order_id`` is
``<connector>-<account>-<bar_epoch>-<symbol>-<n>``, so a second run on one bar repeats the same
ids and the venue (or the persistent fake) answers ``duplicate: true``. A real run stops sending
after the first connector error; the error stays in the report and in the audit. A refusal by the
run's own cap is a row of ``rejected`` and no error: the other orders go on.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from vector_trading import _core
from vector_trading.connectors.caller_limits import CallerLimits
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import Constraints, OrderRequest, OrderType, Side
from vector_trading.connectors.service import AccountRef, ConnectorService, utc_now
from vector_trading.errors import ConfigError
from vector_trading.services import strategy_run
from vector_trading.services.execution.profile_choice import refuse_an_account_with_one
from vector_trading.services.paper import SignalBar, _iso, load_priced, newest_bar, signal_bar
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies import decide
from vector_trading.services.strategies.choice import PAPER, Choice

if TYPE_CHECKING:
    from vector_trading.services.live_orders import OrderStyle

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
            out[str(item["symbol"])] = Constraints.from_document(item)
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ConfigError(
                f"the connector returned an invalid instrument ({exc}). "
                "Run 'vth connectors doctor' and update the connector."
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
            "Run 'vth connectors account <id>:<account>' first."
        ) from exc
    return cash, holdings


@dataclass(frozen=True)
class _Plan:
    """What decides this run: the account's version, another one for a shadow run, or the alpha.

    ``run`` is ``None`` for an alpha. ``deferred`` is a switch that waits for a bar without an
    open order (Spec 40 section 10.2): the old version decides once more, or nothing does when
    the account had none (``idle``). ``pending`` is the version that waits. ``choice`` is the mode
    and the symbols of the assignment that decides, ``None`` where none does. ``assigned``: the
    account has an assignment, of any bar; without one it cannot be on paper."""

    run: strategy_run.VersionRun | None = None
    deferred: bool = False
    idle: bool = False
    pending: str | None = None
    bar: datetime | None = None
    choice: Choice | None = None
    assigned: bool = False

    @property
    def paper(self) -> bool:
        return self.choice is not None and self.choice.paper

    @property
    def symbols(self) -> tuple[str, ...] | None:
        return None if self.choice is None else self.choice.symbols

    @property
    def run_mode(self) -> str | None:
        return None if self.choice is None else self.choice.mode


def _reference_bar(settings: Settings, rows: list[dict[str, Any]]) -> datetime | None:
    """The bar a run decides at when ``--bar`` is not given: the newest bar of the dataset of
    the account's newest version."""
    with strategy_db.connect(settings) as conn:
        for row in reversed(rows):
            if row["strategy"] is None:
                continue
            pins = strategy_db.version(conn, row["strategy"], row["version"])["pins"]
            return newest_bar(*load_priced(settings, pins["data"]["dataset"]))
    return None


def _refuse_with_version(name: str, asked: Mapping[str, Any]) -> None:
    taken = [f"--{key}" for key, value in asked.items() if value]
    if taken:
        raise ConfigError(
            f"{name} pins its alphas, data, profile, backtest and risk settings; take out: "
            f"{', '.join(taken)}."
        )


async def _plan(
    settings: Settings,
    service: ConnectorService,
    key: str,
    *,
    alpha: str,
    strategy: str | None,
    bar: datetime | None,
    dry_run: bool,
    asked: Mapping[str, Any],
) -> _Plan:
    """Who decides (Spec 40 sections 10.1 and 10.2): the version active at the decision bar,
    else the alpha. ``--alpha`` is refused on an account that has a version; ``--strategy`` may
    name another version of a dry run, and must name the active one with ``--live``. The active
    version runs in the mode and on the symbols of its assignment (section 10.6); a shadow run has
    neither."""
    if alpha and strategy:
        raise ConfigError("give --alpha or --strategy, not both.")
    with strategy_db.connect(settings) as conn:
        rows = strategy_db.assigned(conn, key, "9999")["rows"]
    if not rows and strategy is None:
        return _Plan()
    at = bar if bar is not None else _reference_bar(settings, rows)
    stamp = "" if at is None else strategy_db.stamp(at)
    with strategy_db.connect(settings) as conn:
        state = strategy_db.assigned(conn, key, stamp)
    active = state["active"]
    version = None if active is None or active["strategy"] is None else active
    if strategy is not None:
        wanted = strategy
        named = None if version is None else f"{version['strategy']}@{version['version']}"
        if not dry_run and named != wanted:
            runs = "runs no version" if named is None else f"runs {named}"
            raise ConfigError(
                f"{key} {runs}: with --live, --strategy must name the account's active "
                "version. Assign it first, or add --dry-run."
            )
        run = strategy_run.load(settings, wanted)
        _refuse_with_version(run.name, asked)
        slot = Choice.of(version)
        own = named == run.name and (slot.paper or not dry_run)
        return _Plan(run=run, bar=at, choice=slot if own else None, assigned=bool(rows))
    if version is None:
        return _Plan(assigned=True)
    name = f"{version['strategy']}@{version['version']}"
    if alpha:
        raise ConfigError(f"{key} runs {name}. Unassign it first, or assign a version.")
    _refuse_with_version(name, asked)
    index = state["rows"].index(active)
    before = state["rows"][index - 1] if index > 0 else None
    choice = Choice.of(active)
    if choice.paper:  # it sends nothing, so it waits for no order
        return _Plan(strategy_run.load(settings, name), bar=at, choice=choice, assigned=True)
    with strategy_db.connect(settings) as conn:
        done = strategy_db.decisions_of(
            conn, key, (version["strategy"], version["version"]), dry_run=dry_run
        )
    fresh = not any(row["bar"] >= active["effective_from"] for row in done)
    if fresh and await service.open_orders(key):
        old = None if before is None or before["strategy"] is None else before
        if old is None or Choice.of(old).paper:  # a version on paper never sends
            return _Plan(deferred=True, idle=True, pending=name, bar=at, choice=choice)
        run = strategy_run.load(settings, f"{old['strategy']}@{old['version']}")
        return _Plan(run, True, False, name, at, Choice.of(old), assigned=True)
    return _Plan(strategy_run.load(settings, name), bar=at, choice=choice, assigned=True)


def _version_fields(
    plan: _Plan, members: Mapping[str, Mapping[str, float]] | None
) -> dict[str, Any]:
    """The ``strategy``, ``members``, ``switch_deferred`` and ``run_mode`` of a report."""
    kept = {"switch_deferred": plan.deferred, "run_mode": plan.run_mode}
    if plan.run is None:
        return {"strategy": None, "members": [], **kept}
    shown = [
        {
            "alpha": name,
            "weight": plan.run.weights[name],
            "targets": dict(sorted((members or {}).get(name, {}).items())),
        }
        for name in sorted(plan.run.weights)
    ]
    return {
        "strategy": {
            "name": plan.run.strategy,
            "version": plan.run.version,
            "pending": plan.pending,
        },
        "members": shown,
        **kept,
    }


async def run_live(
    settings: Settings,
    *,
    service: ConnectorService,
    target: str,
    alpha: str,
    dataset: str | None,
    max_order_value: float | None,
    profile: str | None = "binance_spot",
    params: Mapping[str, Any] | None = None,
    risk: Mapping[str, Any] | None = None,
    bar: datetime | None = None,
    max_orders_per_bar: int = DEFAULT_MAX_ORDERS_PER_BAR,
    dry_run: bool = True,
    clock: Callable[[], datetime] | None = None,
    strategy: str | None = None,
    order_style: OrderStyle = "market",
) -> dict[str, Any]:
    """Decide one bar and send it through the connector service; return ``vt.live.run.v1``.

    An account with a strategy version decides with it (Spec 40 section 10.1): ``alpha`` is
    refused on it, and ``strategy`` names a version for a shadow run (``dry_run``) or the
    account's own with ``--live``. On paper the run is a dry run whatever ``dry_run`` says.

    ``order_style`` is for the session runner only: ``limit_at_close`` sends LIMIT day orders at
    the close of the bar, and only through a service in demo-only mode (LIV-R21, LIV-R23)."""
    from vector_trading.services import live_orders  # it needs this module

    at_close = order_style == "limit_at_close"
    if at_close and not service.demo_only:
        raise ConfigError("only a live session on a demo account sends LIMIT orders at the close.")
    if max_order_value is None or not math.isfinite(max_order_value) or max_order_value <= 0:
        raise ConfigError(
            "live run needs --max-order-value: a finite number greater than zero, the largest "
            "value of one order. Example: --max-order-value 1000."
        )
    if max_orders_per_bar < 1:
        raise ConfigError("--max-orders-per-bar must be at least 1.")
    most = Decimal(str(max_order_value))
    now = utc_now() if clock is None else clock()
    reference = AccountRef.parse(target)
    refuse_an_account_with_one(settings, reference.key)
    view = service.get_account(reference.key)
    snapshot = await service.account_snapshot(reference.key)
    cash, holdings = _account(snapshot)
    plan = await _plan(
        settings,
        service,
        reference.key,
        alpha=alpha,
        strategy=strategy,
        bar=bar,
        dry_run=dry_run,
        asked={
            "dataset": dataset,
            "profile": profile if profile != "binance_spot" else None,
            "param": params,
            "risk": risk,
        },
    )
    if plan.idle:
        return _idle(plan, reference, view, now, max_order_value, max_orders_per_bar, dry_run)
    members: dict[str, dict[str, float]] | None = None
    net: dict[str, float] = {}
    if plan.run is None:
        signal = signal_bar(
            settings,
            alpha=alpha,
            dataset=dataset,
            profile=profile or "binance_spot",
            params=params,
            cash=cash,
            holdings=holdings,
            risk=risk,
            bar=bar,
            max_order_value=max_order_value,
            max_orders_per_bar=max_orders_per_bar,
            leave_out_bad=True,
        )
    else:
        decided = decide.signal_version(
            settings,
            plan.run,
            cash=cash,
            holdings=holdings,
            bar=bar,
            max_order_value=max_order_value,
            max_orders_per_bar=max_orders_per_bar,
            leave_out_bad=True,
            symbols=plan.symbols,
        )
        signal, members, net = decided.signal, decided.members, decided.net
    interval = int(_core.panel_seconds(signal.interval))
    age = now - signal.bar_end
    if age > timedelta(seconds=2 * interval):
        raise ConfigError(
            f"bar {_iso(signal.bar_end)} is older than now ({_iso(now)}) by {age}, more than "
            f"2 x {signal.interval}; a live run acts only on a current bar. Refresh the dataset."
        )
    if at_close:
        symbols = [str(intent["symbol"]) for intent in signal.intents]
        listed = await live_orders.instruments_of(service, reference.key, symbols)
    else:
        listed = await service.instruments(reference.key)
    constraints = _constraints(listed)
    intents: list[dict[str, Any]] = []
    rejected = _bad_rows(signal)
    accepted: list[tuple[OrderRequest, Decimal]] = []
    for index, intent in enumerate(signal.intents, start=1):
        symbol = str(intent["symbol"])
        delta = float(intent["delta_qty"])
        close = signal.closes.get(symbol)
        price = None if close is None else Decimal(str(close))
        if at_close and close is not None:
            price = live_orders.close_price(close)
        order_id = client_order_id(reference, signal.bar_end, symbol, index)
        row = {
            "client_order_id": order_id,
            "symbol": symbol,
            "delta_qty": delta,
            "reason": str(intent.get("reason", "")),
            "reference_price": None if price is None else str(price),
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
        if price is None or not price.is_finite() or price <= 0:
            rejected.append(
                {
                    **row,
                    "problems": [
                        {
                            "field": "reference_price",
                            "message": (
                                f"'{symbol}' has no positive finite close at the decision bar; "
                                "the run cannot value it at the documented reference price."
                            ),
                        }
                    ],
                }
            )
            continue
        request = OrderRequest(
            client_order_id=order_id,
            symbol=symbol,
            side=Side.BUY if delta > 0 else Side.SELL,
            type=OrderType.MARKET,
            qty=Decimal(str(abs(delta))),
            note=str(intent.get("reason", "")),
        )
        if at_close:
            request, problems = live_orders.at_the_close(request, price, constraints[symbol], most)
        else:
            problems = [
                problem
                for violation in constraints[symbol].ok(request, market_price=price)
                for problem in violation.problems
            ]
        if problems:
            rejected.append({**row, "problems": problems})
            continue
        accepted.append((request, price))
    orders: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    # The bar that was decided may be newer than the one of the plan, so its row counts too.
    if not dry_run and (plan.paper or _on_paper(settings, reference.key, signal.bar_end, plan)):
        dry_run, plan = True, replace(plan, choice=Choice(PAPER, plan.symbols))
    for request, price in accepted:
        rules = constraints[request.symbol]
        try:
            handed = await live_orders.hand_over(
                service, reference.key, request, price, rules, CallerLimits(most), dry_run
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
        if (outcome := handed.outcome) is None:
            row = next(i for i in intents if i["client_order_id"] == request.client_order_id)
            rejected.append({**row, "status": "rejected", "problems": handed.problems})
            continue
        row = handed.request.to_dict()
        row["reference_price"] = str(price)
        row["trusted_price"] = outcome["risk"].get("price")
        row["order_value"] = outcome["risk"].get("order_value")
        row["reduced"] = handed.reduced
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
    if plan.run is not None:
        with strategy_db.connect(settings) as conn:
            strategy_db.add_decision(
                conn,
                reference.key,
                _iso(signal.bar_end),
                dry_run,
                (plan.run.strategy, plan.run.version),
                net,
                members or {},
                len(orders),
                len(errors),
                _iso(now),
            )
    return {
        "bar": _iso(signal.bar_end),
        "alpha": signal.alpha,
        "account": reference.key,
        "dry_run": dry_run,
        "limits": _limits(view, max_order_value, max_orders_per_bar),
        "intents": intents,
        "accepted": [request.to_dict() for request, _ in accepted],
        "rejected": rejected,
        "orders": orders,
        "errors": errors,
        "at": _iso(now),
        **_version_fields(plan, members),
    }


def _on_paper(settings: Settings, key: str, bar: datetime, plan: _Plan) -> bool:
    return plan.assigned and Choice.of(strategy_db.in_force(settings, key, bar)).paper


def _bad_rows(signal: SignalBar) -> list[dict[str, Any]]:
    """A row of ``rejected`` for each symbol that has bars with a bad price: a person sees which
    bars the decision left out. It is no order, so it has no id and no quantity."""
    rows: list[dict[str, Any]] = []
    for symbol, bars in sorted(signal.bad.items()):
        problems = [
            {
                "field": name,
                "message": (
                    f"'{symbol}' has the {name} {price} at the decision bar: the symbol counts as "
                    "without a bar and is not traded."
                ),
            }
            for when, prices in bars
            if when == signal.bar_end
            for name, price in prices.items()
        ]
        earlier = [when for when, _ in bars if when < signal.bar_end]
        if earlier:
            text = (
                f"{len(earlier)} earlier bar(s) of '{symbol}' have a bad price, the newest at "
                f"{_iso(earlier[-1])}: the alpha did not see them."
            )
            problems.append({"field": "bars", "message": text})
        rows.append(
            {
                "client_order_id": "",
                "symbol": symbol,
                "delta_qty": 0.0,
                "reason": "BAD_PRICE",
                "reference_price": None,
                "problems": problems,
            }
        )
    return rows


def _limits(
    view: Mapping[str, Any], max_order_value: float, max_orders_per_bar: int
) -> dict[str, Any]:
    return {
        "max_order_value": max_order_value,
        "max_orders_per_bar": max_orders_per_bar,
        "environment": view.get("environment"),
        "live_enabled": bool(view.get("live_enabled")),
        "account_max_order_value": view.get("max_order_value"),
        "max_orders_per_day": view.get("max_orders_per_day"),
        "max_notional_per_day": view.get("max_notional_per_day"),
    }


def _idle(
    plan: _Plan,
    reference: AccountRef,
    view: Mapping[str, Any],
    now: datetime,
    max_order_value: float,
    max_orders_per_bar: int,
    dry_run: bool,
) -> dict[str, Any]:
    """The report of a bar at which the account's first version waits for an open order and no
    older version exists to decide: nothing is decided and nothing is sent."""
    return {
        "bar": "" if plan.bar is None else _iso(plan.bar),
        "alpha": plan.pending or "",
        "account": reference.key,
        "dry_run": dry_run,
        "limits": _limits(view, max_order_value, max_orders_per_bar),
        "intents": [],
        "accepted": [],
        "rejected": [],
        "orders": [],
        "errors": [],
        "at": _iso(now),
        **_version_fields(_Plan(deferred=True, pending=plan.pending, choice=plan.choice), None),
    }
