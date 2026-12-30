"""The run slot of an account (``live slot``): what runs on it, what could, and how far each
gate of Spec 40 section 10.3 has come, as numbers.

An account runs one strategy version at a time (``account_assignments``). An alpha runs as a
strategy of one member: the slot calls a version of one member an ``alpha`` slot, and an
alpha's choice is the newest saved version whose only member it is. A portfolio has no route
in the engine: it is listed as a source for ``later``, with its reason, and gives no choice.

A person also chooses Paper or Live, and the symbol where the version leaves it open (section 10.6,
``strategies.choice``). ``run_mode`` is that mode; ``mode`` is the kind of the account, as before.

Nothing here writes or sends. The change itself is ``strategies assign`` (preview, then
``--confirm``) and the stop is ``strategies unassign``: the same gates, the same records. There
is no path without the gates (``no_gates`` is always false).

The gates are named as the run slot reads them: ``reproduce`` (a passed reproduce on today's
engine), ``paper`` (the days of a paper session on a live feed, every checked decision
matching), ``bars`` (its decided bars), ``sandbox`` (days and fills on a sandbox account of the
venue) and ``holdout`` (a look at the holdout). A sandbox account asks for the first two; a
live account for all five, as ``strategies assign`` does.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from vector_trading.services.settings import Settings
from vector_trading.services.strategies import choice as chosen_by
from vector_trading.services.strategies import db, evidence
from vector_trading.services.strategies.assign import Service, same

SOURCES = ("alpha", "strategy", "portfolio")
PORTFOLIO_LATER = "A portfolio has no route in the engine yet: it is drawn for later."
#: The commands that change the slot: the only path, with every gate.
CHANGE = {"assign": "strategies assign", "stop": "strategies unassign", "no_gates": False}
METRICS = ("sharpe_ratio", "total_return", "max_drawdown", "win_rate")
MAX_MEMBER_NAMES = 5


def _gate(
    name: str, ok: bool, parts: list[dict[str, Any]], words: str, on: str | None = None
) -> dict[str, Any]:
    return {
        "gate": name,
        "ok": ok,
        "parts": parts,
        "passed_on": on if ok else None,
        "missing": None if ok else words,
    }


def _part(unit: str, done: int, total: int) -> dict[str, Any]:
    return {"unit": unit, "done": int(done), "total": int(total)}


def gates(
    ctx: evidence.Context,
    conn: sqlite3.Connection,
    name: str,
    number: int,
    view: Mapping[str, Any],
    symbols: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """The run slot's gates of ``name@number`` on the account ``view``, with their counts. With
    chosen ``symbols`` only the sandbox time that ran them counts."""
    live = view["environment"] == "LIVE"
    ok, words = evidence.reproducible(conn, f"{name}@{number}")
    out = [_gate("reproduce", ok, [], words)]
    paper = evidence.paper_progress(ctx, conn, name, number, live)
    days_ok = paper["days"] >= paper["need_days"] and not paper["problems"] and paper["checked"] > 0
    out.append(
        _gate(
            "paper",
            days_ok,
            [_part("days", paper["days"], paper["need_days"])],
            paper["words"],
            paper["days_on"],
        )
    )
    if not live:
        return out
    out.append(
        _gate(
            "bars",
            paper["bars"] >= paper["need_bars"],
            [_part("bars", paper["bars"], paper["need_bars"])],
            paper["words"],
            paper["bars_on"],
        )
    )
    sandbox = evidence.sandbox_progress(ctx, conn, name, number, str(view["connector"]), symbols)
    out.append(
        _gate(
            "sandbox",
            bool(sandbox["ok"]),
            [
                _part("days", sandbox["days"], sandbox["need_days"]),
                _part("fills", sandbox["fills"], sandbox["need_fills"]),
            ],
            sandbox["words"],
        )
    )
    ok, words = evidence.holdout_looked_at(conn, name, number)
    out.append(_gate("holdout", ok, [], words))
    return out


def _unsaved(ctx: evidence.Context, view: Mapping[str, Any], alpha: str) -> list[dict[str, Any]]:
    """The gates of an alpha that no saved version holds alone: none has started."""
    live = view["environment"] == "LIVE"
    numbers = ctx.gates
    words = (
        f"No strategy of {alpha} alone is saved. Fit one with {alpha} as its only candidate "
        "(vth strategies fit), save it, then assign it."
    )
    out = [
        _gate("reproduce", False, [], words),
        _gate("paper", False, [_part("days", 0, int(numbers["paper_days"]))], words),
    ]
    if live:
        out += [
            _gate("bars", False, [_part("bars", 0, int(numbers["paper_bars"]))], words),
            _gate(
                "sandbox",
                False,
                [
                    _part("days", 0, int(numbers["sandbox_days"])),
                    _part("fills", 0, int(numbers["sandbox_fills"])),
                ],
                words,
            ),
            _gate("holdout", False, [], words),
        ]
    return out


def _metrics(block: Mapping[str, Any] | None) -> dict[str, Any]:
    return {key: (block or {}).get(key) for key in METRICS}


def _newest(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """The newest version of every strategy, by name."""
    return [db.versions(conn, name)[0] for name, _ in db.names(conn)]


def _alone(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """The newest saved version of one member for each alpha, by the alpha's name."""
    out: dict[str, dict[str, Any]] = {}
    for name, _ in db.names(conn):
        for row in db.versions(conn, name):
            members = row["pins"]["members"]
            if len(members) != 1:
                continue
            alpha = members[0]["alpha"]
            if alpha not in out or row["created"] > out[alpha]["created"]:
                out[alpha] = row
    return out


def _targets(
    ctx: evidence.Context,
    conn: sqlite3.Connection,
    pins: Mapping[str, Any],
    seen: dict[str, list[str]],
) -> dict[str, Any]:
    """Where a version trades: the symbols of the dataset it pins, as this machine holds it
    (``[]`` when the dataset is not here), and whether the person picks one of them (``pick``) or
    it runs on all (``fixed``). ``seen`` keeps each dataset's symbols for one call."""
    dataset = str((pins.get("data") or {}).get("dataset") or "")
    if dataset not in seen:
        seen[dataset] = chosen_by.dataset_symbols(ctx.settings, pins)
    symbols = seen[dataset]
    return {
        "mode": "pick" if chosen_by.leaves_open(conn, pins, symbols) else "fixed",
        "symbols": list(symbols),
        "futures": chosen_by.futures(pins),
    }


def _choice(
    ctx: evidence.Context,
    conn: sqlite3.Connection,
    view: Mapping[str, Any],
    source: str,
    name: str,
    row: Mapping[str, Any] | None,
    fallback: Mapping[str, Any] | None = None,
    seen: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    if row is None:
        return {
            "source": source,
            "name": name,
            "version": None,
            "strategy": None,
            "assign": None,
            "description": "",
            "members": 1,
            "metrics": _metrics(fallback),
            "targets": {"mode": "fixed", "symbols": [], "futures": False},
            "research_only": False,
            "gates": _unsaved(ctx, view, name),
        }
    ref = f"{row['strategy']}@{row['version']}"
    pins = row["pins"]
    return {
        "source": source,
        "name": name,
        "version": row["version"],
        "strategy": ref,
        "assign": ref,
        "description": row.get("note") or "",
        "members": len(pins["members"]),
        "metrics": _metrics(pins["metrics"]["out_of_sample"]),
        "targets": _targets(ctx, conn, pins, {} if seen is None else seen),
        "research_only": False,
        "gates": gates(ctx, conn, row["strategy"], row["version"], view),
    }


def choices(
    ctx: evidence.Context,
    conn: sqlite3.Connection,
    view: Mapping[str, Any],
    source: str,
    query: str,
    alphas: list[str],
    latest: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The strategies or the alphas whose name holds ``query``, each with its gates on the
    account and its target symbols (those of the dataset its version pins; read only, the change
    stays ``strategies assign``). ``alphas`` are the library's names, ``latest`` their newest
    backtest's metrics."""
    words = query.strip().lower()
    seen: dict[str, list[str]] = {}
    if source == "portfolio":  # the row of ``sources`` says why there is none
        return []
    if source == "strategy":
        rows = [r for r in _newest(conn) if words in r["strategy"].lower()]
        return [_choice(ctx, conn, view, "strategy", r["strategy"], r, seen=seen) for r in rows]
    alone = _alone(conn)
    names = sorted({*alphas, *alone})
    return [
        _choice(ctx, conn, view, "alpha", name, alone.get(name), latest.get(name), seen)
        for name in names
        if words in name.lower()
    ]


def _record(conn: sqlite3.Connection, key: str, active: Mapping[str, Any]) -> dict[str, Any] | None:
    for row in db.assignments(conn, key, 1_000):
        if same(active, row) and row["effective_from"] == active["effective_from"]:
            passed = sum(1 for g in row["gates"] if g.get("ok"))
            return {
                "preview_id": row["preview_id"],
                "by": row["by"],
                "at": row["at"],
                "gates_passed": passed,
                "gates_total": len(row["gates"]),
                "no_gates": False,
            }
    return None


def _signal(decided: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    if not decided:
        return None, []
    last = decided[-1]
    targets = last["targets"]
    text = ", ".join(f"{s} {float(w):+.4f}" for s, w in sorted(targets.items()))
    return {"at": last["bar"], "text": text or "no position"}, sorted(targets)


def _slot(
    ctx: evidence.Context,
    conn: sqlite3.Connection,
    view: Mapping[str, Any],
    state: Mapping[str, Any],
) -> dict[str, Any] | None:
    active = state["active"]
    if active is None or active["strategy"] is None:
        return None
    key = str(view["key"])
    name, number = str(active["strategy"]), int(active["version"])
    row = db.version(conn, name, number)
    members = [m["alpha"] for m in row["pins"]["members"]]
    alone = len(members) == 1
    chosen = chosen_by.Choice.of(active)
    signal, symbols = _signal(db.decisions_of(conn, key, (name, number), dry_run=chosen.paper))
    current, previous = state["current"], state["previous"]
    back = (
        current is not None
        and previous is not None
        and previous["strategy"] is not None
        and not same(previous, current)
    )
    return {
        "account": key,
        "source": "alpha" if alone else "strategy",
        "name": members[0] if alone else name,
        "strategy": f"{name}@{number}",
        "version": number,
        "members": len(members),
        "member_names": members[:MAX_MEMBER_NAMES],
        "symbols": symbols,
        "mode": "live" if view["environment"] == "LIVE" else "paper",
        "run_mode": chosen.mode,
        "picked": chosen.document()["symbols"],
        "since": active["effective_from"],
        "last_signal": signal,
        "record": _record(conn, key, active),
        "gates": gates(ctx, conn, name, number, view, chosen.symbols),
        "can_roll_back": back,
        "later": False,
    }


def _pending(state: Mapping[str, Any]) -> dict[str, Any] | None:
    found = state["pending"]
    if found is None:
        return None
    return {
        "strategy": found["strategy"],
        "version": found["version"],
        "effective_from": found["effective_from"],
        "run_mode": None if found["strategy"] is None else chosen_by.Choice.of(found).mode,
        "picked": chosen_by.Choice.of(found).document()["symbols"],
    }


async def read(
    settings: Settings,
    service: Service,
    account: str,
    *,
    source: str | None = None,
    query: str = "",
    alphas: Callable[[], list[str]] = list,
    latest: Callable[[], Mapping[str, Mapping[str, Any]]] = dict,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """``vt.live.slot.v1`` of ``account``: its slot (or ``None``), the change waiting for its
    bar, the sources and, with ``source``, the choices of that source. Every call is a read."""
    from vector_trading.connectors.service import AccountRef

    key = AccountRef.parse(account).key
    view = service.get_account(key)
    now = (clock or db.now)()
    ctx = evidence.Context(
        settings, now, service.accounts(), lambda k: service.fill_journal(k).read()[0]
    )
    with db.connect(settings) as conn:
        state = db.assigned(conn, key, db.stamp(now))
        slot = _slot(ctx, conn, view, state)
        found = (
            choices(ctx, conn, view, source, query, alphas(), latest())
            if source is not None
            else []
        )
    return {
        "account": key,
        "environment": view["environment"],
        "halted": bool(view.get("halted")),
        "slot": slot,
        "pending": _pending(state),
        "sources": [
            {"source": "alpha", "available": True, "later": False, "reason": None},
            {"source": "strategy", "available": True, "later": False, "reason": None},
            {"source": "portfolio", "available": False, "later": True, "reason": PORTFOLIO_LATER},
        ],
        "source": source,
        "choices": found,
        "modes": chosen_by.modes(service, key),
        "change": dict(CHANGE),
    }
