"""A look at the holdout of a fit (Spec 40 section 5.3): the days no fold trained or tested
on, run like the walk-forward in blocks, stored as a ``strategy_holdout`` run."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from typing import Any

from vector_trading import _core
from vector_trading.services.backtest import engine_version
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id
from vector_trading.services.strategies import db, fit, flags, ledger, panel, pinned
from vector_trading.services.strategies.document import member_weights, weights_table
from vector_trading.services.strategies.errors import StrategyNotFound, invalid
from vector_trading.services.strategies.members import Member, Setup
from vector_trading.services.strategies.sources import inputs

Progress = Callable[[str, float, str], None]


def fit_run(store: Store, run_id: str) -> dict[str, Any]:
    """The stored run of a whole, succeeded fit."""
    run = store.find_run(run_id)
    if run is None or run["kind"] != "strategy_fit":
        raise StrategyNotFound(f"'{run_id}' is not a fit run. List them with: vth runs list.")
    if run["state"] != "succeeded":
        raise invalid([("run", f"the fit {run['id']} is {run['state']}, not succeeded.")])
    if run["metrics"]["until"] is not None:
        raise invalid([("run", f"the fit {run['id']} stopped at the correlation step.")])
    return run


def run_holdout(
    settings: Settings,
    store: Store,
    run_id: str,
    by: str,
    cancel: Any = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Compute the holdout of a fit, record the look and return its document
    (``vt.strategies.holdout.v1``). A look that fails or is cancelled records nothing."""
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    began = time.monotonic()
    source = fit_run(store, run_id)
    document = source["metrics"]
    if document["periods"]["holdout"] is None:
        raise invalid([("run", f"the fit {source['id']} has no holdout.")])
    job = pinned.job(
        document["data"],
        document["candidates"],
        document["request"],
        source["diagnostics"]["pins"],
    )
    info, profile, sources = inputs(settings, job.request, job.pinned)
    look_run = new_run_id()
    store.create_run(
        look_run,
        "strategy_holdout",
        {"fit_run": source["id"]},
        dataset=job.request["dataset"],
        dataset_fingerprint=info["fingerprint"],
        profile=job.request["profile"],
        engine_version=engine_version(),
    )
    try:
        setup = fit.prepare(settings, job, info, profile)
        if panel.rows_fingerprint(setup.bars) != document["data"]["rows_fingerprint"]:
            raise invalid([("dataset", "its rows changed since the fit. Fit again, then look.")])
        members = fit.run_members(setup, sources, token, report)
        report("ledger", 70.0, "holdout")
        result, series = _compute(setup, job.request, document, members, token)
        held = result["period"]
        with db.connect(settings) as conn:
            number = db.looks_at(conn, job.request["dataset"], held["start"], held["end"]) + 1
        at = db.stamp(db.now())
        look = {"number": number, "by": by, "at": at}
        warnings = [
            flags.holdout_below_half(
                result["metrics"]["holdout"]["sharpe_ratio"],
                document["metrics"]["out_of_sample"]["sharpe_ratio"],
                job.request["warn"]["oos_ratio"],
            ),
            flags.holdout_seen(number - 1),
        ]
        out = {
            "run": look_run,
            "fit_run": source["id"],
            **result,
            "look": look,
            "warnings": [w for w in warnings if w is not None],
        }
        metrics = dict(out)
        for key in fit.LINE_KEYS:
            metrics[key] = result["metrics"]["holdout"].get(key)
        token.check()
        store.finish_run(
            look_run,
            "succeeded",
            int((time.monotonic() - began) * 1000),
            metrics=metrics,
            series=series,
        )
        with db.connect(settings) as conn:
            db.add_look(
                conn,
                source["id"],
                look_run,
                job.request["dataset"],
                held["start"],
                held["end"],
                by,
                at,
            )
        return out
    except BaseException as exc:
        fit.failed(store, look_run, exc, began)
        raise


def _compute(
    setup: Setup,
    request: Mapping[str, Any],
    document: Mapping[str, Any],
    members: Mapping[str, Member],
    token: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The blocks of ``step_days`` days, each fitted on the days before it, and one ledger
    that starts flat on the first day and carries its positions across them."""
    walk = request["walk_forward"]
    days: Sequence[date] = setup.bars.days
    first = date.fromisoformat(document["periods"]["holdout"]["start"])
    held = [d for d in days if d >= first]
    returns = {name: member.returns for name, member in members.items()}
    previous = {
        m["alpha"]: m["weight"] for m in document["folds"][-1]["members"] if m["weight"] > 0
    }
    blocks = []
    rows = []
    traded = []
    equal = []
    for number, start in enumerate(range(0, len(held), walk["step_days"])):
        token.check()
        test = held[start : start + walk["step_days"]]
        stop = days.index(test[0]) - walk["embargo_days"]
        begin = 0 if walk["mode"] == "expanding" else max(0, stop - walk["window_days"])
        train = list(days[begin:stop])
        found = fit.window_of(setup, request, returns, train, previous, f"Block {number}")
        previous = found.weights.traded
        target = found.weights.target
        traded.append((test, found.weights.traded))
        equal.append((test, dict.fromkeys(target, 1.0 / len(target))))
        rows.append({"fold": number, "test": panel.period(test), "members": member_weights(found)})
        blocks.append(
            {
                "block": number,
                "train": panel.period(train),
                "test": panel.period(test),
                "members": [
                    {"alpha": name, "weight": weight}
                    for name, weight in sorted(found.weights.traded.items())
                ],
            }
        )
    last = held[-1]
    main = ledger.run(
        setup,
        ledger.blended(setup.bars, members, ledger.schedule(traded)),
        first,
        last,
        token,
    )
    benchmark = ledger.run(
        setup,
        ledger.blended(setup.bars, members, ledger.schedule(equal)),
        first,
        last,
        token,
    )
    result = {
        "period": panel.period(held),
        "blocks": blocks,
        "metrics": {"holdout": main.block, "equal_weight": benchmark.block},
    }
    series = {
        "equity": ledger.equity_table(main.result),
        "equal_weight": ledger.equity_table(benchmark.result),
        "weights": weights_table(rows),
    }
    return result, series
