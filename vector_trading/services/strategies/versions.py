"""Versions (Spec 40 sections 8 and 11.4): save a fit with its pins, and read them back as
the list, one version, the difference of two and an account's history. A version never
changes."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping
from datetime import date
from typing import Any

from vector_trading.services.settings import Settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import db, pinned
from vector_trading.services.strategies.errors import invalid
from vector_trading.services.strategies.holdout import fit_run
from vector_trading.services.strategies.request import NAME_RE

_REF = re.compile(r"^([a-z][a-z0-9_]{1,63})@([1-9][0-9]{0,8})$")
#: The id of a Returns view (``strategies returns``): research only, never a version.
RETURNS_VIEW = re.compile(r"^rv_[0-9a-f]{16}$")
HISTORY_LIMIT = 50


def parse_ref(ref: str) -> tuple[str, int]:
    """``NAME@V`` as its two parts. The id of a Returns view is refused with the reason
    ``research_only``: it has no profile, so nothing can assign, run or paper-trade it."""
    if RETURNS_VIEW.match(ref):
        raise invalid(
            [
                (
                    "version",
                    f"{ref} is a Returns view: research only, with no profile, so it cannot "
                    "run on an account. Fit a strategy of its candidates on a profile "
                    "(vth strategies fit), save it and assign the saved NAME@V.",
                )
            ],
            reason="research_only",
        )
    found = _REF.match(ref)
    if found is None:
        raise invalid([("version", f"'{ref}' is not NAME@V, such as crypto_core@3.")])
    return found[1], int(found[2])


def row_of(settings: Settings, ref: str) -> dict[str, Any]:
    """The stored row of ``NAME@V`` with its pins."""
    name, number = parse_ref(ref)
    with db.connect(settings) as conn:
        return db.version(conn, name, number)


def save(
    settings: Settings, store: Store, run_id: str, name: str, note: str, by: str
) -> dict[str, Any]:
    """Save a fit as the next version of ``name``."""
    if not NAME_RE.match(name):
        raise invalid([("name", f"'{name}' is not a strategy name ({NAME_RE.pattern}).")])
    run = fit_run(store, run_id)
    fit = run["metrics"]
    kept = run["diagnostics"]["pins"]
    if fit["reproduce_of"] is not None:
        raise invalid([("run", f"{run['id']} reproduces {fit['reproduce_of']}: not a new fit.")])
    if kept["unsavable"]:
        raise invalid([("run", f"the fit {run['id']} cannot be saved: {kept['unsavable']}")])
    refit_of = None
    if fit["from_version"] is not None:
        strategy, refit_of = parse_ref(fit["from_version"])
        if strategy != name:
            raise invalid([("name", f"a refit of {fit['from_version']} is saved as '{strategy}'.")])
    pins = _pins(fit, kept)
    with db.connect(settings) as conn:
        number = db.add_version(conn, name, run["id"], refit_of, pins, note, by, db.stamp(db.now()))
    return document(settings, name, number)


def _pins(fit: Mapping[str, Any], kept: Mapping[str, Any]) -> dict[str, Any]:
    """The pins of section 8.1, with the profile's content and every fold's weights."""
    candidates = {c["alpha"]: c for c in fit["candidates"]}
    periods = fit["periods"]
    return {
        "members": [
            {
                "alpha": member["alpha"],
                "source_hash": candidates[member["alpha"]]["source_hash"],
                "params": candidates[member["alpha"]]["params"],
                "weight": member["weight"],
                "first_saved": candidates[member["alpha"]]["first_saved"],
            }
            for member in fit["next"]["members"]
        ],
        "candidates": [
            {
                key: candidates[name][key]
                for key in ("alpha", "source_hash", "params", "next", "folds_selected")
            }
            for name in sorted(candidates)
        ],
        "settings": {key: fit["request"][key] for key in pinned.SETTINGS},
        "backtest": kept["backtest"],
        "risk": kept["risk"],
        "profile": kept["profile"],
        "engine_version": fit["engine_version"],
        "operators": kept["operators"],
        "data": fit["data"],
        "windows": {key: periods[key] for key in ("next", "oos", "holdout", "refit_due")},
        "metrics": fit["metrics"],
        "warnings": fit["warnings"],
        "variants": fit["variants"],
        "folds": fit["folds"],
        "next": fit["next"],
    }


def _version_document(conn: sqlite3.Connection, row: Mapping[str, Any]) -> dict[str, Any]:
    pins = row["pins"]
    return {
        "strategy": row["strategy"],
        "version": row["version"],
        "created": row["created"],
        "created_by": row["created_by"],
        "note": row["note"],
        "fit_run": row["fit_run"],
        "refit_of": row["refit_of"],
        "members": pins["members"],
        "candidates": [
            {key: c[key] for key in ("alpha", "source_hash", "next", "folds_selected")}
            for c in pins["candidates"]
        ],
        "settings": pins["settings"],
        "backtest": pins["backtest"],
        "risk": pins["risk"],
        "profile": {
            "id": pins["profile"]["id"],
            "content_hash": pins["profile"]["content_hash"],
        },
        "engine_version": pins["engine_version"],
        "operators": pins["operators"],
        "data": pins["data"],
        "windows": pins["windows"],
        "metrics": pins["metrics"],
        "warnings": pins["warnings"],
        "variants": pins["variants"],
        "looks": db.looks_of(conn, row["fit_run"]),
    }


def document(settings: Settings, name: str, number: int | None) -> dict[str, Any]:
    """``vt.strategies.version.v1``."""
    with db.connect(settings) as conn:
        return _version_document(conn, db.version(conn, name, number))


def _due(pins: Mapping[str, Any]) -> bool:
    return db.now().date() > date.fromisoformat(pins["windows"]["refit_due"])


def _head(row: Mapping[str, Any]) -> dict[str, Any]:
    """What the list shows of one version."""
    pins = row["pins"]
    return {
        "version": row["version"],
        "created": row["created"],
        "dataset": pins["data"]["dataset"],
        "interval": pins["data"]["interval"],
        "profile": pins["profile"]["id"],
        "members": len(pins["members"]),
        "method": pins["settings"]["weights"]["method"],
        "metrics": pins["metrics"]["out_of_sample"],
        "warnings": sum(w["severity"] == "warning" for w in pins["warnings"]),
        "due": _due(pins),
        "refit_due": pins["windows"]["refit_due"],
    }


def listing(
    settings: Settings,
    paper: list[dict[str, Any]],
    since: str | None = None,
    until: str | None = None,
) -> dict[str, Any]:
    """``vt.strategies.list.v1``. ``paper`` are the paper sessions of versions. Each item's
    ``fit_in_window`` is its newest version created from ``since`` to ``until`` (``created``
    texts, both included; ``None`` leaves that side open), or null; ``warnings`` are that fit's
    and ``refit_due`` the newest version's."""
    items = []
    at = db.stamp(db.now())
    with db.connect(settings) as conn:
        for name, created in db.names(conn):
            found = db.versions(conn, name)
            newest = _head(found[0])
            inside = next(
                (
                    _head(row)
                    for row in found
                    if (since is None or row["created"] >= since)
                    and (until is None or row["created"] <= until)
                ),
                None,
            )
            items.append(
                {
                    "name": name,
                    "created": created,
                    "versions": len(found),
                    "newest": newest,
                    "fit_in_window": inside,
                    "warnings": inside["warnings"] if inside else 0,
                    "refit_due": newest["refit_due"],
                    "accounts": [
                        {k: a[k] for k in ("account", "environment", "version", "since")}
                        for a in db.accounts_of(conn, name, at)
                        if a["state"] == "active"
                    ],
                    "paper": [
                        {k: s[k] for k in ("session", "version", "since")}
                        for s in paper
                        if s["strategy"] == name
                    ],
                }
            )
    return {"since": since, "until": until, "items": items}


def show(
    settings: Settings, name: str, number: int | None, paper: list[dict[str, Any]]
) -> dict[str, Any]:
    """``vt.strategies.show.v1``. The stages of section 10.3 are the gates' evidence and are
    not computed here."""
    at = db.stamp(db.now())
    with db.connect(settings) as conn:
        found = db.versions(conn, name)
        row = db.version(conn, name, number)
        version = _version_document(conn, row)
        accounts = db.accounts_of(conn, name, at)
        reproduced = _reproduced(conn, f"{name}@{row['version']}")
    return {
        "version": version,
        "versions": [
            {
                "version": v["version"],
                "created": v["created"],
                "refit_of": v["refit_of"],
                "members": len(v["pins"]["members"]),
                "method": v["pins"]["settings"]["weights"]["method"],
                "sharpe_ratio": v["pins"]["metrics"]["out_of_sample"]["sharpe_ratio"],
                "refit_due": v["pins"]["windows"]["refit_due"],
                "note": v["note"],
                "created_by": v["created_by"],
            }
            for v in found
        ],
        "stages": [],
        "accounts": accounts,
        "paper": [
            {k: s[k] for k in ("session", "version", "since", "state")}
            for s in paper
            if s["strategy"] == name
        ],
        "reproduced": reproduced,
        "due": _due(row["pins"]),
    }


def _reproduced(conn: sqlite3.Connection, ref: str) -> dict[str, Any] | None:
    """The newest finished reproduce of a version."""
    rows = conn.execute(
        "SELECT id, created, engine_version, request_json, metrics_json FROM runs "
        "WHERE kind = 'strategy_fit' AND state = 'succeeded' ORDER BY created DESC, rowid DESC"
    )
    for row in rows:
        if json.loads(row["request_json"]).get("reproduce_of") != ref:
            continue
        return {
            "run": row["id"],
            "at": row["created"],
            "engine_version": row["engine_version"],
            "ok": json.loads(row["metrics_json"])["reproduced"]["ok"],
        }
    return None


def _flat(prefix: str, value: Any, out: dict[str, Any]) -> None:
    if isinstance(value, Mapping):
        for key, inner in value.items():
            _flat(f"{prefix}.{key}", inner, out)
    else:
        out[prefix] = value


def diff(settings: Settings, a: str, b: str) -> dict[str, Any]:
    """``vt.strategies.diff.v1``: the members, and every setting, data fact and metric that
    differs."""
    sides = [row_of(settings, ref)["pins"] for ref in (a, b)]
    members = [{m["alpha"]: m for m in pins["members"]} for pins in sides]
    flat: list[dict[str, Any]] = [{}, {}]
    for pins, out in zip(sides, flat, strict=True):
        for part in ("settings", "data", "metrics"):
            _flat(part, pins[part], out)
    return {
        "a": a,
        "b": b,
        "members": [
            {
                "alpha": name,
                "a": _side(members[0].get(name)),
                "b": _side(members[1].get(name)),
            }
            for name in sorted({*members[0], *members[1]})
        ],
        "changes": [
            {"key": key, "a": flat[0].get(key), "b": flat[1].get(key)}
            for key in sorted({*flat[0], *flat[1]})
            if flat[0].get(key) != flat[1].get(key)
        ],
    }


def _side(member: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if member is None:
        return None
    return {"source_hash": member["source_hash"], "weight": member["weight"]}


def history(settings: Settings, account: str, limit: int) -> dict[str, Any]:
    """``vt.strategies.history.v1``: the account's changes, newest first."""
    if limit < 1:
        raise invalid([("limit", "must be at least 1.")])
    with db.connect(settings) as conn:
        return {"account": account, "items": db.assignments(conn, account, limit)}
