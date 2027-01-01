"""Assign a strategy version to an account (Spec 40 sections 10 and 11.5).

``preview`` reads the account and answers ``vt.strategies.assign.v1``: the gates of section
10.3 for the target with their evidence, the orders the switch would send and the decision bar
it would take effect at. It changes nothing. ``confirm`` reads the account again and records the
change (a row of ``account_assignments``) only when every gate passes and the preview still
holds: the same versions, modes and symbols on both sides, the same positions and the same next
decision bar.

A change may choose a mode and symbols (section 10.6, ``strategies.choice``). A slot on ``paper``
sends no order, so it asks for ``reproducible``, ``results_shown`` and ``trade_diff`` only. Every
other change asks for the gates of section 10.3, and ``live`` also for a proved demo account.

Nothing here sends an order. The switch's orders go at the first decision bar after the confirm,
through ``live run`` and under every guard of ``ConnectorService`` (Spec 33 section 14.4).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from vector_trading import _core
from vector_trading.connectors.models import Side
from vector_trading.errors import ConfigError
from vector_trading.services import strategy_run
from vector_trading.services.execution import profile_choice
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import choice, db, decide, evidence, versions
from vector_trading.services.strategies.errors import StrategyGate, invalid

ASSIGN, ROLLBACK, UNASSIGN = "assign", "rollback", "unassign"

#: The most orders one decision sends (the same default as ``live run``).
MAX_ORDERS_PER_BAR = 50


class Service(Protocol):
    """The part of ``ConnectorService`` a switch reads. Every call is a read."""

    def get_account(self, target: str) -> dict[str, Any]: ...
    def accounts(self) -> list[dict[str, Any]]: ...
    async def account_snapshot(self, target: str) -> dict[str, Any]: ...
    async def open_orders(self, target: str) -> list[dict[str, Any]]: ...
    def supports_quote(self, target: str) -> bool: ...
    async def quote(self, target: str, symbol: str, *, at: datetime | None = None) -> Any: ...
    def fill_journal(self, target: str) -> Any: ...
    async def instrument(self, target: str, symbol: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Target:
    """What a person asks for: ``assign`` a ``NAME@V``, ``rollback`` or ``unassign``. ``run_mode``,
    ``symbols`` and ``execution_profile``, ``<id>[@<version>]`` or ``none``, are chosen with an
    ``assign`` only."""

    action: str
    ref: str | None = None
    run_mode: str | None = None
    symbols: tuple[str, ...] | None = None
    execution_profile: str | None = None


def next_bar(now: datetime, interval: str) -> datetime:
    """The first bar end after ``now``: bars end on multiples of their size since the epoch."""
    seconds = int(_core.panel_seconds(interval))
    return datetime.fromtimestamp((int(now.timestamp()) // seconds + 1) * seconds, UTC)


def _ref(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None or row["strategy"] is None:
        return None
    chosen = choice.Choice.of(row).document()
    if (profile := row.get("execution_profile")) is not None:
        chosen["execution_profile"] = profile
    return {"strategy": row["strategy"], "version": row["version"], **chosen}


def _name(ref: Mapping[str, Any]) -> str:
    return f"{ref['strategy']}@{ref['version']}"


def same(one: Mapping[str, Any], other: Mapping[str, Any] | None) -> bool:
    """Whether two assignments run alike: the version, the mode, the symbols and the execution
    profile."""
    if other is None or (one["strategy"], one["version"]) != (other["strategy"], other["version"]):
        return False
    if one.get("execution_profile") != other.get("execution_profile"):
        return False
    return choice.Choice.of(one).same(choice.Choice.of(other))


def _gate(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"gate": name, "ok": ok, "detail": detail}


def _decimal(value: Any, what: str) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ConfigError(f"the connector's {what} '{value}' is not a number.") from exc


def _plain(value: Decimal) -> str:
    """A decimal string without an exponent."""
    text = format(value.normalize(), "f")
    return text if text not in ("-0", "") else "0"


# -- the switch's orders -----------------------------------------------------------------------


async def _switch(
    settings: Settings,
    service: Service,
    key: str,
    view: Mapping[str, Any],
    ref: str,
    symbols: tuple[str, ...] | None,
) -> dict[str, Any]:
    """The orders that take the account's positions to ``ref``'s target at the latest bar, at
    the latest prices, and the account's limits on them. Reads only."""
    snapshot = await service.account_snapshot(key)
    cash = _decimal(snapshot["cash"], "cash")
    holdings = {
        str(p["symbol"]): (
            float(_decimal(p["qty"], "position")),
            float(_decimal(p["avg_price"], "price")),
        )
        for p in snapshot["positions"]
    }
    run = strategy_run.load(settings, ref)
    cap = view.get("max_order_value")
    # No order limit goes to the simulator: it would trim an order to the cap and hide that the
    # switch exceeds it. The account's own limits are checked below, on the whole switch.
    decided = decide.signal_version(
        settings, run, cash=float(cash), holdings=holdings, symbols=symbols
    )
    taker = float(run.profile.taker_fee_bps)
    slip = float(run.config.get("slippage_bps", 0.0) or 0.0)
    touch = service.supports_quote(key)
    trades: list[dict[str, Any]] = []
    problems: list[str] = []
    buys = sells = Decimal(0)
    for intent in decided.signal.intents:
        symbol, delta = str(intent["symbol"]), float(intent["delta_qty"])
        side = Side.BUY if delta > 0 else Side.SELL
        close = decided.signal.closes.get(symbol)
        price = None if close is None else Decimal(str(close))
        if touch:
            quote = await service.quote(key, symbol)
            if quote is not None:
                price = quote.ask if side is Side.BUY else quote.bid
        if price is None or price <= 0:
            problems.append(f"{symbol}: no price to value the order at.")
            continue
        qty = Decimal(str(abs(delta)))
        value = qty * price
        cost = value * Decimal(str((taker + slip) / 10_000))
        trades.append(
            {
                "symbol": symbol,
                "side": side.value,
                "qty": _plain(qty),
                "value": _plain(value.quantize(Decimal("0.01"))),
                "est_cost": _plain(cost.quantize(Decimal("0.01"))),
            }
        )
        if side is Side.BUY:
            buys += value + cost
        else:
            sells += value - cost
        if cap is not None and value > _decimal(cap, "max_order_value"):
            problems.append(f"{symbol}: its value {_plain(value)} is above max_order_value {cap}.")
    # A rejection that left some quantity trimmed the order; one that left none dropped it.
    problems.extend(
        f"{r['symbol']}: the order was dropped ({r['code']})."
        for r in decided.signal.rejections
        if not float(r.get("allowed_qty", 0.0))
    )
    if len(trades) > MAX_ORDERS_PER_BAR:
        problems.append(
            f"{len(trades)} orders are more than the {MAX_ORDERS_PER_BAR} one bar sends."
        )
    daily = view.get("max_orders_per_day")
    if daily is not None and len(trades) > int(daily):
        problems.append(
            f"{len(trades)} orders are more than the account's max_orders_per_day {daily}."
        )
    if cash + sells < buys:
        problems.append(
            f"the account has cash {_plain(cash)} for orders that need {_plain(buys - sells)}."
        )
    return {
        "bar": decided.signal.bar_end,
        "interval": run.interval,
        "currency": str(snapshot.get("currency") or view.get("caps_currency") or ""),
        "trades": trades,
        "problems": problems,
        "positions": {s: str(q) for s, (q, _) in sorted(holdings.items())},
        "orders": len(trades),
        "run": run,
    }


# -- one preview -------------------------------------------------------------------------------


def _preview_id(parts: Mapping[str, Any]) -> str:
    """``ap_`` and 16 hex of what makes a preview hold: the account, the two versions with their
    modes, symbols and execution profiles, the positions and the decision bar. Prices are left
    out, so a tick never stales a preview. A version without a mode, symbols and a profile is
    hashed as before there were any (LIV-R28)."""
    parts = {**parts, "from": _hashed(parts["from"]), "to": _hashed(parts["to"])}
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return "ap_" + hashlib.sha256(text.encode()).hexdigest()[:16]


def _hashed(ref: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if ref is None:
        return None
    if ref.get("execution_profile") is not None:
        return dict(ref)
    if ref["run_mode"] is None and ref["symbols"] is None:
        return {"strategy": ref["strategy"], "version": ref["version"]}
    return dict(ref)


def _results(row: Mapping[str, Any]) -> dict[str, Any]:
    pins = row["pins"]
    return {"metrics": pins["metrics"], "warnings": pins["warnings"]}


async def _build(
    settings: Settings, service: Service, account: str, target: Target, now: datetime
) -> dict[str, Any]:
    """The preview of a change, without its ``confirmed``."""
    from vector_trading.connectors.service import AccountRef

    key = AccountRef.parse(account).key
    view = service.get_account(key)
    live = view["environment"] == "LIVE"
    chosen = choice.asked(target.run_mode, target.symbols)
    if target.action != ASSIGN and chosen != choice.Choice():
        raise invalid([("--mode", f"--mode and --symbol do not go with --{target.action}.")])
    if target.action != ASSIGN and target.execution_profile is not None:
        said = f"--execution-profile does not go with --{target.action}."
        raise invalid([("--execution-profile", said)])
    at = db.stamp(now)
    with db.connect(settings) as conn:
        state = db.assigned(conn, key, at)
        current = _ref(state["current"])
        to: dict[str, Any] | None
        if target.action == ASSIGN:
            name, number = versions.parse_ref(str(target.ref))
            db.version(conn, name, number)  # an unknown version is STRATEGY_NOT_FOUND
            to = {"strategy": name, "version": number, **chosen.document()}
            if (text := target.execution_profile) is not None:
                to["execution_profile"] = profile_choice.of_text(settings, text)
        elif target.action == ROLLBACK:
            to = _ref(state["previous"])
            if state["current"] is None or to is None:
                raise invalid([("--rollback", f"{key} has no earlier version to roll back to.")])
        else:
            to = None
            if current is None:
                raise invalid([("account", f"{key} runs no version: nothing to unassign.")])
        chosen = choice.Choice.of(to)  # a roll back gives the mode and the symbols of its row too
        if to is not None and same(to, current):
            raise invalid([("version", f"{key} already runs {_name(to)}{chosen.words()}.")])
        row = db.version(conn, to["strategy"], to["version"]) if to else None
        base = db.version(conn, current["strategy"], current["version"]) if current else None
        ctx = evidence.Context(
            settings, now, service.accounts(), lambda k: service.fill_journal(k).read()[0]
        )
        refit = row is not None and row["refit_of"] is not None
        profile = None
        if row is not None and to is not None:
            profile = choice.profile_block(settings, key, to, row["pins"], now)
        gates: list[dict[str, Any]] = []
        results = None if row is None else _results(row)
        switch: dict[str, Any] | None = None
        if row is not None and to is not None:
            ref = _name(to)
            if chosen.run_mode == choice.LIVE:
                choice.require_demo(service, key)
            await choice.require_symbols(settings, conn, service, key, ref, row["pins"], chosen)
            gates.append(_gate("reproducible", *evidence.reproducible(conn, ref)))
            gates.append(_gate("results_shown", *_shown(row)))
            if target.action == ASSIGN and not chosen.paper:
                gates.append(
                    _gate(
                        "paper_stage",
                        *evidence.paper_stage(ctx, conn, to["strategy"], to["version"], live),
                    )
                )
                if live:
                    gates.append(
                        _gate(
                            "sandbox_stage",
                            *evidence.sandbox_stage(
                                ctx,
                                conn,
                                to["strategy"],
                                to["version"],
                                str(view["connector"]),
                                chosen.symbols,
                            ),
                        )
                    )
                if refit:
                    gates.append(
                        _gate(
                            "shadow_stage",
                            *evidence.shadow_stage(
                                ctx, conn, key, to["strategy"], to["version"], chosen.symbols
                            ),
                        )
                    )
                if live:
                    gates.append(
                        _gate(
                            "holdout_looked_at",
                            *evidence.holdout_looked_at(conn, to["strategy"], to["version"]),
                        )
                    )
            switch = await _switch(settings, service, key, view, ref, chosen.symbols)
            gates.append(_gate("trade_diff", *_diff(switch, chosen.paper)))
            if target.action == ROLLBACK or not chosen.paper:
                gates.append(_gate("limits", not switch["problems"], _limits(switch)))
                open_orders = await service.open_orders(key)
                gates.append(_gate("no_open_orders", not open_orders, _open(open_orders, key)))
            interval = switch["interval"]
        else:
            assert base is not None  # noqa: S101 - an unassign has a version to leave
            interval = base["pins"]["data"]["interval"]
            gates.append(_gate("trade_diff", True, "no orders: the positions stay as they are"))
            snapshot = await service.account_snapshot(key)
            switch = {
                "trades": [],
                "currency": str(snapshot.get("currency") or view.get("caps_currency") or ""),
                "positions": {
                    str(p["symbol"]): str(p["qty"])
                    for p in sorted(snapshot["positions"], key=lambda p: p["symbol"])
                },
            }
    effective = db.stamp(next_bar(now, interval))
    cost = sum((Decimal(t["est_cost"]) for t in switch["trades"]), Decimal(0))
    return {
        "preview_id": _preview_id(
            {
                "account": key,
                "action": target.action,
                "from": current,
                "to": to,
                "effective_from": effective,
                "positions": switch["positions"],
            }
        ),
        "account": key,
        "environment": view["environment"],
        "action": target.action,
        "from": current,
        "to": to,
        "effective_from": effective,
        "gates": gates,
        "execution_profile": profile,
        "results": results,
        "trades": switch["trades"],
        "est_cost": _plain(cost.quantize(Decimal("0.01"))),
        "currency": switch["currency"],
        "confirmed": None,
        "ok": all(g["ok"] for g in gates) and (profile is None or profile["problem"] is None),
    }


def _shown(row: Mapping[str, Any]) -> tuple[bool, str]:
    pins = row["pins"]
    warnings = sum(w["severity"] == "warning" for w in pins["warnings"])
    return True, (
        "the out-of-sample, in-sample and equal-weight blocks and "
        f"{len(pins['warnings'])} notes ({warnings} warnings) are in the preview; "
        "the confirm carries its preview_id"
    )


def _diff(switch: Mapping[str, Any], paper: bool) -> tuple[bool, str]:
    total = sum((Decimal(t["est_cost"]) for t in switch["trades"]), Decimal(0))
    would = " it would send, on paper none is sent" if paper else ""
    return True, (
        f"{switch['orders']} orders{would}, estimated cost "
        f"{_plain(total.quantize(Decimal('0.01')))} "
        f"{switch['currency']}".rstrip()
    )


def _limits(switch: Mapping[str, Any]) -> str:
    if switch["problems"]:
        return "Limits: " + " ".join(switch["problems"])
    return f"{switch['orders']} orders pass the account's caps, the risk settings and its cash"


def _open(orders: list[dict[str, Any]], key: str) -> str:
    if orders:
        return (
            f"No open orders: {key} has {len(orders)} open. The switch waits for a bar without one."
        )
    return "no open orders"


async def preview(
    settings: Settings,
    service: Service,
    account: str,
    target: Target,
    *,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """``vt.strategies.assign.v1`` for a change: every gate with its evidence, the orders of the
    switch, the decision bar and the ``preview_id``. Nothing changes."""
    return await _build(settings, service, account, target, (clock or db.now)())


async def confirm(
    settings: Settings,
    service: Service,
    account: str,
    target: Target,
    preview_id: str,
    by: str,
    *,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Record the change when every gate passes, its execution profile can be used and the preview
    still holds. The gates, the profile and the account are read again: a refused confirm changes
    nothing and asks for a new preview."""
    clock = clock or db.now
    now = clock()
    found = await _build(settings, service, account, target, now)
    if found["preview_id"] != preview_id:
        raise StrategyGate(
            f"{found['account']} has changed since the preview "
            "(the versions, the mode, the symbols, the execution profile, the positions or the "
            "decision bar). "
            "Preview again."
        )
    profile = found["execution_profile"]
    if profile is not None and profile["problem"] is not None:
        raise choice.refusal(profile)
    failed = [g for g in found["gates"] if not g["ok"]]
    if failed:
        raise StrategyGate(
            "A gate fails: " + " ".join(g["detail"] for g in failed),
            [(g["gate"], g["detail"]) for g in failed],
        )
    to = found["to"]
    with db.connect(settings) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _ref(db.assigned(conn, found["account"], db.stamp(now))["current"]) != found["from"]:
            raise StrategyGate(
                f"{found['account']} has changed since the preview (the versions). Preview again."
            )
        # The reads above may take until its bar closes. A row is never stored for a bar that may be
        # decided already: that decision was made, and its orders sent, by the row before.
        if db.stamp(clock()) >= found["effective_from"]:
            raise StrategyGate(
                f"{found['account']} has changed since the preview (the decision bar). "
                "Preview again."
            )
        db.add_assignment(
            conn,
            found["account"],
            found["action"],
            None if to is None else (to["strategy"], to["version"]),
            found["effective_from"],
            found["preview_id"],
            found["gates"],
            by,
            db.stamp(now),
            run_mode=None if to is None else to["run_mode"],
            symbols=None if to is None else to["symbols"],
            execution_profile=None if to is None else to.get("execution_profile"),
        )
    found["confirmed"] = {"by": by, "at": db.stamp(now)}
    return found
