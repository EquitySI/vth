"""The fit of Spec 40: member returns, the walk-forward, the next weights and the results,
stored as a ``strategy_fit`` run."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from vector_trading import _core
from vector_trading.errors import VectorTradingError
from vector_trading.services.backtest import engine_version, iso_table
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id
from vector_trading.services.strategies import ledger, panel, windows
from vector_trading.services.strategies import members as member_runs
from vector_trading.services.strategies.document import (
    Window,
    candidate_of,
    data_of,
    dropped_of,
    member_weights,
    members_table,
    warn,
    weights_table,
)
from vector_trading.services.strategies.errors import invalid
from vector_trading.services.strategies.members import Member, Setup, Source
from vector_trading.services.strategies.sources import Pinned, inputs, operators

#: The seven keys of the metrics line (Spec 16 section 17.5), copied to the top of a fit run.
LINE_KEYS = (
    "total_return",
    "sharpe_ratio",
    "max_drawdown",
    "fee_rate",
    "turnover",
    "win_rate",
    "round_trips",
)

Progress = Callable[[str, float, str], None]


@dataclass(frozen=True)
class Job:
    request: dict[str, Any]
    until: str | None = None
    from_version: str | None = None
    reproduce_of: str | None = None
    pinned: Pinned | None = None
    #: A last look at the document before it is stored (the reproduce comparison).
    finish: Callable[[dict[str, Any]], None] = field(default=lambda document: None)


def run_fit(
    settings: Settings,
    store: Store,
    job: Job,
    cancel: Any = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Compute and store one fit, and return its document (``vt.strategies.fit.v1``)."""
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    began = time.monotonic()
    request = job.request
    info, profile, sources = inputs(settings, request, job.pinned)
    run_id = new_run_id()
    stored = {
        **request,
        "until": job.until,
        "from_version": job.from_version,
        "reproduce_of": job.reproduce_of,
    }
    store.create_run(
        run_id,
        "strategy_fit",
        stored,
        dataset=request["dataset"],
        dataset_fingerprint=info["fingerprint"],
        profile=request["profile"],
        engine_version=engine_version(),
    )
    try:
        report("load", 5.0, request["dataset"])
        setup = prepare(settings, job, info, profile)
        members = run_members(setup, sources, token, report)
        document, series, pins = compute(settings, setup, job, members, info, token, report)
        document["run"] = run_id
        job.finish(document)
        pins.update(operators(settings, run_id, sources))
        metrics = dict(document)
        headline = (document["metrics"] or {}).get("out_of_sample") or {}
        for key in LINE_KEYS:
            metrics[key] = headline.get(key)
        store.finish_run(
            run_id,
            "succeeded",
            int((time.monotonic() - began) * 1000),
            metrics=metrics,
            diagnostics={"pins": pins},
            series=series,
        )
        report("done", 100.0, "")
        return document
    except BaseException as exc:
        failed(store, run_id, exc, began)
        raise


def failed(store: Store, run_id: str, exc: BaseException, began: float) -> None:
    cancelled = type(exc).__name__ == "CancelledError"
    store.finish_run(
        run_id,
        "cancelled" if cancelled else "failed",
        int((time.monotonic() - began) * 1000),
        error=None if cancelled else f"{type(exc).__name__}: {exc}",
    )


def prepare(settings: Settings, job: Job, info: Mapping[str, Any], profile: Any) -> Setup:
    """The settings every backtest of the job shares, and its rows."""
    request = job.request
    if job.pinned is not None:
        member_runs.require_operators(settings, job.pinned.operators)
    try:
        config = _core.BacktestConfig.from_dict(request["backtest"])
    except VectorTradingError as exc:
        raise invalid([("backtest", str(exc))]) from exc
    try:
        risk = _core.RiskConfig.from_dict(request["risk"])
        risk.validate(profile)
    except VectorTradingError as exc:
        raise invalid([("risk", str(exc))]) from exc
    bars = panel.load(settings, request["dataset"], request["start"], request["end"], profile)
    return Setup(settings, request["dataset"], info["fingerprint"], bars, profile, config, risk)


def run_members(
    setup: Setup, sources: Sequence[Source], token: Any, report: Progress
) -> dict[str, Member]:
    out = {}
    for index, source in enumerate(sources):
        token.check()
        report("candidates", 10.0 + 50.0 * index / len(sources), source.alpha)
        out[source.alpha] = member_runs.run(setup, source, index, token)
    return out


def window_of(
    setup: Setup,
    request: Mapping[str, Any],
    returns: windows.Returns,
    train: list[date],
    previous: Mapping[str, float] | None,
    label: str,
) -> Window:
    """The selection and the weights of the window that ends at ``train[-1]``."""
    corr = request["correlation"]
    selection = windows.select(
        returns, setup.bars.days, train, corr, setup.days_per_year, setup.risk_free
    )
    weights = windows.blend(
        returns,
        selection.kept,
        train,
        request["weights"],
        corr["min_days"],
        previous,
        len(request["candidates"]) == 1,
        label,
    )
    return Window(train, selection, weights)


def holdout_start(end: date, months: int) -> date | None:
    """The first day of the last ``months`` calendar months up to ``end``."""
    if not months:
        return None
    return panel.add_months(end + timedelta(days=1), -months)


def compute(
    settings: Settings,
    setup: Setup,
    job: Job,
    members: Mapping[str, Member],
    info: Mapping[str, Any],
    token: Any,
    report: Progress,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The document, the series and the pins of a fit from its members' returns."""
    request, bars = job.request, setup.bars
    walk = request["walk_forward"]
    days = bars.days
    end = days[-1]
    first_held = holdout_start(end, request["holdout_months"])
    before = [d for d in days if first_held is None or d < first_held]
    held = [d for d in days if first_held is not None and d >= first_held]
    returns = {name: member.returns for name, member in members.items()}
    next_train = days[-walk["window_days"] :]

    folds: list[windows.Fold] = []
    trained: list[Window] = []
    previous: Mapping[str, float] | None = None
    if job.until is None:
        folds = windows.folds(before, walk, request["dataset"])
        for number, fold in enumerate(folds):
            token.check()
            found = window_of(setup, request, returns, fold.train, previous, f"Fold {number}")
            previous = found.weights.traded
            trained.append(found)
        upcoming = window_of(setup, request, returns, next_train, previous, "The next window")
        selection = upcoming.selection
    else:
        upcoming = None
        selection = windows.select(
            returns,
            days,
            next_train,
            request["correlation"],
            setup.days_per_year,
            setup.risk_free,
        )

    correlation = windows.matrices(returns, selection.order, days, request["correlation"])
    candidates = [
        candidate_of(members[name], days, selection, upcoming, trained) for name in selection.order
    ]
    refit_due = end + timedelta(days=walk["step_days"])
    document: dict[str, Any] = {
        "run": "",
        "until": job.until,
        "from_version": job.from_version,
        "reproduce_of": job.reproduce_of,
        "request": request,
        "data": data_of(request, setup, info),
        "periods": {
            "unused": None,
            "oos": None,
            "holdout": panel.period(held),
            "next": panel.period(next_train),
            "refit_due": refit_due.isoformat(),
        },
        "candidates": candidates,
        "correlation": correlation,
        "folds": [],
        "next": None,
        "metrics": None,
        "members": [],
        "residual": None,
        "warnings": [],
        "variants": 0,
        "holdout_looks": 0,
        "engine_version": engine_version(),
        "reproduced": None,
    }
    series: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    if upcoming is not None:
        report("ledger", 70.0, "out of sample")
        series, extra = _out_of_sample(setup, document, members, folds, trained, upcoming, token)

    pins = {
        "profile": {
            "id": request["profile"],
            "content": setup.profile.to_dict(),
            "content_hash": setup.profile.profile_hash,
        },
        "backtest": setup.config.to_dict(),
        "risk": setup.risk.to_dict(),
    }
    warn(settings, setup, document, members, extra, held)
    return document, series, pins


def _out_of_sample(
    setup: Setup,
    document: dict[str, Any],
    members: Mapping[str, Member],
    folds: Sequence[windows.Fold],
    trained: Sequence[Window],
    upcoming: Window,
    token: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The three metric blocks, the folds, the members and the series."""
    returns = {name: member.returns for name, member in members.items()}
    traded = [(f.test, w.weights.traded) for f, w in zip(folds, trained, strict=True)]
    equal = [
        (f.test, dict.fromkeys(w.weights.target, 1.0 / len(w.weights.target)))
        for f, w in zip(folds, trained, strict=True)
    ]
    first, last = folds[0].test[0], folds[-1].test[-1]
    oos = [day for fold in folds for day in fold.test]
    weights = ledger.schedule(traded)
    target = ledger.blended(setup.bars, members, weights)
    main = ledger.run(setup, target, first, last, token)
    flat = ledger.blended(setup.bars, members, ledger.schedule(equal))
    benchmark = ledger.run(setup, flat, first, last, token)
    inside, sharpes = ledger.in_sample(
        setup, returns, [(w.train, w.weights.traded) for w in trained]
    )
    shares = ledger.contributions(setup, members, weights, main.result, first, last)
    equity = ledger.day_equity(main.result, first)

    standalone = []
    for name in sorted(shares.total):
        token.check()
        member = members[name]
        begin = max(first, member.first_day or first)
        alone = ledger.run(setup, member.target, begin, last, token)
        standalone.append(
            {
                "alpha": name,
                "contribution": shares.total[name],
                "standalone": alone.block,
                "standalone_from": begin.isoformat(),
            }
        )

    risk = windows.risk_shares(returns, upcoming.weights.traded, upcoming.train)
    document["folds"] = [
        {
            "fold": number,
            "train": panel.period(fold.train),
            "test": panel.period(fold.test),
            "method_used": found.weights.method_used,
            "step": found.weights.step,
            "members": member_weights(found),
            "dropped": dropped_of(found),
            "train_sharpe": sharpes[number],
            "test_return": ledger.period_return(equity, fold.test, setup.cash),
        }
        for number, (fold, found) in enumerate(zip(folds, trained, strict=True))
    ]
    document["next"] = {
        "method_used": upcoming.weights.method_used,
        "step": upcoming.weights.step,
        "members": [
            {"alpha": name, "weight": weight, "risk_share": risk.get(name)}
            for name, weight in sorted(upcoming.weights.traded.items())
        ],
    }
    if document["request"]["walk_forward"]["mode"] == "rolling":
        before = [d for d in setup.bars.days if d < folds[0].train[0]]
        document["periods"]["unused"] = panel.period(before)
    document["periods"]["oos"] = panel.period(oos)
    document["metrics"] = {
        "out_of_sample": main.block,
        "in_sample": inside,
        "equal_weight": benchmark.block,
    }
    document["members"] = standalone
    document["residual"] = shares.residual

    series = {
        "equity": ledger.equity_table(main.result),
        "equal_weight": ledger.equity_table(benchmark.result),
        "weights": weights_table(document["folds"]),
        "contributions": shares.series,
        "members": members_table(members, setup.bars.days),
    }
    for name, table in (("trades", main.result.trades), ("positions", main.result.positions)):
        rows = iso_table(table)
        if rows is not None:
            series[name] = rows
    return series, {"oos": oos, "trained": trained, "upcoming": upcoming, "risk": risk}
