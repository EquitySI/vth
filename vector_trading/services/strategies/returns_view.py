"""The Returns view (``strategies returns``): the daily returns of a few alphas that trade one
target symbol, side by side on the days they share. It is research only: it has no profile, is
never stored and can never run on an account (``versions.parse_ref`` refuses its id).

Each candidate is an alpha, read as its newest succeeded backtest whose request trades the
target alone (``range.symbols`` is exactly ``[target]``), or a backtest run named by id. The
returns are the engine's day bucketing of the stored equity table (``run_returns``), so they
are net of the costs each run paid under its own profile.

A request is refused, with a stable ``reason`` in the error's details, when a candidate has no
backtest (``no_backtest``), trades another symbol (``mixed_targets``), the runs read different
datasets (``mixed_datasets``) or time zones (``mixed_timezones``), or they share fewer than
``min_days`` days (``too_few_days``).

With a method the view also mixes the returns of the candidates (``combined``, made by
``returns_combine``), which refuses with ``walk_forward`` or ``weights``.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date
from typing import Any

import polars as pl

from vector_trading.services import run_returns
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import returns_combine
from vector_trading.services.strategies.errors import invalid
from vector_trading.services.strategies.request import DEFAULTS, MAX_CANDIDATES

#: The fewest shared days, the correlation's ``min_days`` default of a fit (Spec 40 section 12).
MIN_DAYS = int(DEFAULTS["correlation"]["min_days"])
#: The range ``min_days`` may take: a fit's ``correlation.min_days`` lowest, its longest window.
MIN_DAYS_RANGE = (20, 2520)
#: Refusal reasons, in the order they are checked.
REASONS = (
    "candidates",
    "no_backtest",
    "mixed_targets",
    "mixed_datasets",
    "mixed_timezones",
    "too_few_days",
    "walk_forward",
    "weights",
)
NOTES = (
    "Research only: a Returns view has no profile, is not saved and cannot run on an account.",
    "Each return is the candidate's own backtest equity, net of the fees and slippage of the "
    "profile that run used; nothing here nets positions between candidates.",
)

Problems = list[tuple[str, str]]


def _refuse(reason: str, problems: Problems) -> None:
    if problems:
        raise invalid(problems, reason=reason)


def _check_request(target: str, names: list[str], min_days: int) -> None:
    problems: Problems = []
    if not target.strip():
        problems.append(("target", "give the target symbol, such as BTCUSDT."))
    if not 1 <= len(names) <= MAX_CANDIDATES:
        problems.append(("candidates", f"give 1 to {MAX_CANDIDATES} candidates."))
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        problems.append(("candidates", f"named more than once: {', '.join(twice)}."))
    low, high = MIN_DAYS_RANGE
    if not low <= min_days <= high:
        problems.append(("min_days", f"{min_days} is outside {low} to {high}."))
    _refuse("candidates", problems)


def _symbols_text(symbols: list[str] | None) -> str:
    return "every symbol of its dataset" if symbols is None else ", ".join(symbols)


def _resolve(
    store: Store, target: str, index: int, name: str, problems: dict[str, Problems]
) -> dict[str, Any] | None:
    """The run that stands for candidate ``name``, or ``None`` with its problem recorded."""
    field = f"candidates[{index}]"
    runs = store.succeeded_backtests(name)
    if runs:
        alone = [r for r in runs if r["symbols"] == [target]]
        if alone:
            found = alone[0]
            return {"candidate": name, "alpha": name, **found}
        newest = runs[0]
        problems["mixed_targets"].append(
            (
                field,
                f"{name} has no backtest of {target} alone: its newest (run {newest['id']}) "
                f"trades {_symbols_text(newest['symbols'])}. The candidates of one Returns "
                f"view share one target: backtest it with --symbols {target}.",
            )
        )
        return None
    run = store.find_run(name)
    if run is None or run["kind"] != "backtest" or run["state"] != "succeeded":
        problems["no_backtest"].append(
            (field, f"{name} is neither an alpha with a succeeded backtest nor such a run.")
        )
        return None
    symbols = ((run.get("request") or {}).get("range") or {}).get("symbols")
    symbols = symbols if isinstance(symbols, list) else None
    if symbols != [target]:
        problems["mixed_targets"].append(
            (
                field,
                f"run {run['id']} of {run['alpha']} trades {_symbols_text(symbols)}, not "
                f"{target} alone: the candidates of one Returns view share one target.",
            )
        )
        return None
    picked = {k: run[k] for k in ("id", "dataset", "profile", "created")}
    return {"candidate": name, "alpha": run["alpha"], **picked, "symbols": symbols}


def _one_of(
    chosen: list[dict[str, Any]], key: str, reason: str, what: str, problems: dict[str, Problems]
) -> None:
    """Every chosen run has the ``key`` of the first one, or the others are problems."""
    first = chosen[0]
    for item in chosen:
        if item[key] != first[key]:
            problems[reason].append(
                (
                    f"candidates[{item['index']}]",
                    f"{item['candidate']} reads {what} {item[key]} and {first['candidate']} "
                    f"reads {first[key]}: a Returns view takes one {what}.",
                )
            )


def _clean(value: Any) -> float | None:
    return None if value is None or not math.isfinite(float(value)) else float(value)


def _correlation(frame: pl.DataFrame, columns: list[str]) -> list[list[float | None]]:
    """Pearson correlation of every pair of ``columns`` on the rows of ``frame``."""
    exprs = [
        pl.corr(pl.col(a), pl.col(b)).alias(f"{i}_{j}")
        for i, a in enumerate(columns)
        for j, b in enumerate(columns)
    ]
    row = frame.select(exprs).row(0, named=True)
    size = range(len(columns))
    return [[_clean(row[f"{i}_{j}"]) for j in size] for i in size]


def _ident(target: str, min_days: int, runs: list[str]) -> str:
    text = json.dumps({"target": target, "min_days": min_days, "runs": runs}, sort_keys=True)
    return "rv_" + hashlib.sha256(text.encode()).hexdigest()[:16]


def _days_per_year(store: Store, runs: list[str]) -> int | None:
    """The trading days per year of the profile stored with every run, or ``None`` when one is
    unknown or two differ."""
    found: set[int | None] = set()
    for run in runs:
        profile = (store.run_inputs(run) or {}).get("profile")
        days = profile.get("trading_days_per_year") if isinstance(profile, dict) else None
        found.add(days if type(days) is int and days > 0 else None)
    return found.pop() if len(found) == 1 else None


def build(
    settings: Settings,
    store: Store,
    target: str,
    candidates: list[str],
    min_days: int = MIN_DAYS,
    method: str | None = None,
    limits: Mapping[str, float | None] | None = None,
) -> dict[str, Any]:
    """The Returns view of ``candidates`` on ``target``, or ``StrategyInvalid`` with the
    ``reason`` of the first refusal and every problem of that reason. With a ``method`` the
    candidates are combined under ``limits`` (``cap``, ``floor``, ``max_change``)."""
    target = target.strip()
    _check_request(target, candidates, min_days)
    problems: dict[str, Problems] = {reason: [] for reason in REASONS}
    chosen = []
    for index, name in enumerate(candidates):
        found = _resolve(store, target, index, name, problems)
        if found is not None:
            chosen.append({**found, "index": index})
    _refuse("no_backtest", problems["no_backtest"])
    _refuse("mixed_targets", problems["mixed_targets"])
    _one_of(chosen, "dataset", "mixed_datasets", "dataset", problems)
    _refuse("mixed_datasets", problems["mixed_datasets"])
    series = []
    for item in chosen:
        data = run_returns.daily_returns(settings, store, store.get_run(item["id"]))
        item["timezone"] = data["timezone"]
        series.append(data)
    _one_of(chosen, "timezone", "mixed_timezones", "time zone", problems)
    _refuse("mixed_timezones", problems["mixed_timezones"])

    names = [str(item["candidate"]) for item in chosen]
    # Columns c0, c1, ...: a candidate may be named like the date column.
    columns = [f"c{index}" for index in range(len(chosen))]
    frames = [
        pl.DataFrame({"date": data["date"], column: data["return"]})
        for column, data in zip(columns, series, strict=True)
    ]
    shared = frames[0]
    for frame in frames[1:]:
        shared = shared.join(frame, on="date", how="inner")
    shared = shared.sort("date")
    if shared.height < min_days:
        own = ", ".join(f"{n} {d['days']}" for n, d in zip(names, series, strict=True))
        _refuse(
            "too_few_days",
            [
                (
                    "candidates",
                    f"the candidates share {shared.height} days, fewer than min_days "
                    f"{min_days} (days of each: {own}). Backtest them over a longer common "
                    "period, or lower --min-days.",
                )
            ],
        )
    dates = [str(d) for d in shared["date"]]
    members = []
    for item, name, key, data in zip(chosen, names, columns, series, strict=True):
        column = shared[key]
        members.append(
            {
                "candidate": name,
                "alpha": item["alpha"],
                "run": item["id"],
                "days": int(data["days"]),
                "first_day": data["date"][0] if data["date"] else None,
                "last_day": data["date"][-1] if data["date"] else None,
                "mean": _clean(column.mean()),
                "vol": _clean(column.std()) if column.len() > 1 else None,
                "total_return": _clean((1 + column).product() - 1),
            }
        )
    combined = None
    if method is not None:
        whole = shared.drop_nulls().filter(pl.all_horizontal(pl.col(columns).is_finite()))
        days = [date.fromisoformat(str(d)) for d in whole["date"]]
        combined = returns_combine.combine(
            {
                name: dict(zip(days, whole[key].to_list(), strict=True))
                for name, key in zip(names, columns, strict=True)
            },
            method,
            limits or {},
            _days_per_year(store, [item["id"] for item in chosen]),
        )
    return {
        "id": _ident(target, min_days, [item["id"] for item in chosen]),
        "kind": "returns",
        "research_only": True,
        "assignable": False,
        "profile": None,
        "target": target,
        "dataset": chosen[0]["dataset"],
        "timezone": chosen[0]["timezone"],
        "min_days": min_days,
        "period": {"start": dates[0], "end": dates[-1], "days": len(dates)},
        "candidates": members,
        "dates": dates,
        "returns": {
            name: [_clean(v) for v in shared[key]] for name, key in zip(names, columns, strict=True)
        },
        "correlation": {"names": names, "matrix": _correlation(shared, columns)},
        "combined": combined,
        "notes": list(NOTES),
    }
