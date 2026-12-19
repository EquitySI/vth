"""Run a book: evaluate each alpha and strategy leg, simulate the book through the core and store
one run (Spec 10 section 13.6).

``book`` reads and checks the book file; this module runs a book that passed the check. Every rule
of a book is the core's: nothing is recomputed here.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

from vector_trading import _core
from vector_trading.services import backtest as backtest_service
from vector_trading.services import book as book_service
from vector_trading.services.book import (
    JOINER,
    SETTING_KEYS,
    Leg,
    Prepared,
    Progress,
    book_name,
    check,
    refuse,
)
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id


def _joined(values: list[str]) -> str:
    return JOINER.join(dict.fromkeys(values))


def _config(mapping: Mapping[str, Any]) -> Any:
    """The simulation settings of every leg, as the pre-check reads them."""
    return _core.BacktestConfig.from_dict({k: mapping[k] for k in SETTING_KEYS if k in mapping})


def _inputs(prepared: Prepared, run_id: str) -> dict[str, Any]:
    """What goes into ``config_hash`` of a book run: the book, each leg's profile (whole), data
    and alpha (a strategy leg's version and the hash of its pinned members), the engine and the
    custom operators."""
    return {
        "kind": "book",
        "book": prepared.mapping,
        "legs": [
            {
                "id": leg.id,
                "profile_id": leg.profile_id,
                "profile": leg.profile.to_dict(),
                "profile_hash": backtest_service.params_hash(leg.profile.to_dict()),
                "dataset": leg.dataset_id,
                "data_fingerprint": leg.fingerprint,
                "alpha": leg.alpha_name,
                "source_sha": _source_sha(leg),
                "params": leg.params if leg.alpha else None,
            }
            for leg in prepared.legs
        ],
        "engine_version": backtest_service.engine_version(),
        "operators": backtest_service.operator_identity(run_id)[0],
    }


def _source_sha(leg: Leg) -> str | None:
    if leg.version is not None:
        return str(leg.version.source_hash)
    return leg.spec.source_hash if leg.spec is not None else None


def _weigh(
    settings: Settings,
    leg: Leg,
    mapping: Mapping[str, Any],
    config: Any,
    token: Any,
    report: Progress,
) -> tuple[int | None, Any, int]:
    """``(check_bars, weights, alpha_ms)`` of an alpha or strategy leg: the look-ahead pre-check
    and the parity proof of its alpha, or of every member of its version, on the leg's own bars."""
    request: dict[str, Any] = {
        "dataset": leg.dataset_id,
        "config": {k: mapping[k] for k in SETTING_KEYS if k in mapping},
    }
    report("check", 15.0, f"look-ahead pre-check of {leg.id}")
    if leg.version is not None:
        bars, weights, took, _parts = leg.version.weigh(
            settings, request, config, leg.df, leg.fingerprint or "", token
        )
        return bars, weights, took
    request.update(alpha=leg.alpha, params=leg.params)
    return backtest_service.leg_weights(
        settings, leg.spec, request, config, leg.df, leg.fingerprint or "", leg.params,
        token, report,
    )  # fmt: skip


def _events(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The events of the run: the book's, then each leg's with its ``leg`` named. Each carries the
    keys of a book event (``t``, ``kind``, ``detail``) and the keys of a backtest event
    (``datetime``, ``type``), so both readers find theirs."""
    found: list[dict[str, Any]] = [dict(e) for e in summary.get("events", [])]
    for leg in summary.get("legs", []):
        for event in leg.get("events", []):
            found.append({**event, "detail": {**event.get("detail", {}), "leg": leg["id"]}})
    found.sort(key=lambda e: str(e.get("t")))
    return [{**e, "datetime": e.get("t"), "type": e.get("kind")} for e in found]


def _sum(leg_counts: list[Mapping[str, Any]]) -> dict[str, int]:
    total: dict[str, int] = {}
    for counts in leg_counts:
        for key, value in counts.items():
            total[key] = total.get(key, 0) + int(value)
    return total


def run_book(
    settings: Settings,
    store: Store,
    mapping: Mapping[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    run_id: str | None = None,
    reuse: bool = False,
    save: bool = True,
    results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one book and store it as one run of kind ``backtest``. Returns the answer of
    ``vt.backtest.v1`` with ``book`` set.

    A refused book raises one ``ConfigError`` with every problem and stores nothing. With
    ``reuse`` a stored run with the same inputs is returned with ``reused: True``. A ``results``
    mapping receives the core's ``BookResult`` as ``"book"``.
    """
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or new_run_id()
    began = time.monotonic()
    report("load", 5.0, book_name(mapping))
    prepared, problems = check(settings, mapping)
    if problems:
        raise refuse(problems)
    name = book_name(mapping)
    legs = prepared.legs
    inputs = _inputs(prepared, run_id)
    key = backtest_service.config_key(inputs)
    if reuse and save:
        found = backtest_service._reused(store, key[0], prepared.mapping)
        if found is not None:
            report("done", 100.0, f"reused run {found['run_id']}")
            return found
    version = backtest_service.engine_version()
    datasets = _joined([leg.dataset_id for leg in legs])
    profiles = _joined([leg.profile_id for leg in legs])
    fingerprints = _joined([leg.fingerprint or "" for leg in legs])
    if save:
        store.create_run(
            run_id,
            "backtest",
            {"book": prepared.mapping, "save": save},
            alpha=name,
            source_hash=None,
            dataset=datasets,
            dataset_fingerprint=fingerprints,
            profile=profiles,
            config_hash=key[0],
            config_json=key[1],
            engine_version=version,
        )
    try:
        token.check()
        config = _config(mapping)
        weights: dict[int, Any] = {}
        checked_bars: list[int] = []
        alpha_ms = 0
        for leg in legs:
            if not leg.evaluated:
                continue
            token.check()
            bars, weights[leg.index], took = _weigh(settings, leg, mapping, config, token, report)
            alpha_ms += took
            if bars is not None:
                checked_bars.append(bars)
        report("simulate", 55.0, f"alpha evaluated in {alpha_ms} ms")
        token.check()
        result = _core.simulate_book(
            book_service.core_book(mapping), book_service.core_legs(prepared, weights), cancel=token
        )
        if results is not None:
            results["book"] = result
        report("store", 90.0, "")
        summary = {"name": name, **result.summary}
        texts: dict[int, Any] = {}
        equity = backtest_service.iso_table(result.equity, texts)
        series: dict[str, Any] = {"equity": equity}
        leg_diag: list[Mapping[str, Any]] = []
        for leg in legs:
            part = result.leg(leg.id)
            series[f"equity@{leg.id}"] = backtest_service.iso_table(part.equity, texts)
            series[f"trades@{leg.id}"] = backtest_service.iso_table(part.trades, texts)
            series[f"positions@{leg.id}"] = backtest_service.iso_table(part.positions, texts)
            leg_diag.append(part.diagnostics)
        events = _events(summary)
        days = summary["common_days"]
        times = (equity or {}).get("datetime") or []
        diagnostics = {
            "bars": days,
            "check_bars": min(checked_bars) if checked_bars else 0,
            "checked": bool(checked_bars),
            "fill_at": config.fill_at,
            "interval": "1d",
            "rejection_counts": _sum([d.get("rejection_counts", {}) for d in leg_diag]),
            "rule_counts": _sum([d.get("rule_counts", {}) for d in leg_diag]),
            "symbols": sum(int(d.get("symbols", 0)) for d in leg_diag),
            "too_short": any(bool(d.get("too_short")) for d in leg_diag),
            "alpha_ms": alpha_ms,
            "legs": len(legs),
        }
        changed = backtest_service.operators_changed(inputs.get("operators"), run_id)
        if changed:
            diagnostics["reuse"] = f"never: {changed}"
        duration = int((time.monotonic() - began) * 1000)
        out: dict[str, Any] = {
            "run_id": run_id,
            "alpha": name,
            "alpha_name": name,
            "dataset": datasets,
            "profile": profiles,
            "params": {},
            "data_fingerprint": fingerprints,
            "engine_version": version,
            "currency": summary["currency"],
            "period": {
                "start": times[0] if times else None,
                "end": times[-1] if times else None,
                "bars": days,
            },
            "metrics": summary["metrics"],
            "trades_count": sum(int(leg["fills"]) for leg in summary["legs"]),
            "diagnostics": diagnostics,
            "events": events,
            "equity_curve": backtest_service.equity_curve(equity or {}),
            "assumptions": summary["assumptions"],
            "duration_ms": duration,
            "saved": bool(save),
            "book": summary,
            "equity": equity if not save else None,
        }
        if changed or backtest_service.operators_problem(inputs):
            out["not_reused"] = changed or backtest_service.operators_problem(inputs)
        if save:
            body = backtest_service.canonical_json({k: v for k, v in out.items() if k != "equity"})
            store.finish_run(
                run_id,
                "succeeded",
                duration,
                metrics=summary["metrics"],
                diagnostics=diagnostics,
                events=events,
                series={k: v for k, v in series.items() if v is not None},
                artifacts=[
                    (
                        backtest_service.params_hash(prepared.mapping),
                        "main",
                        "result",
                        "json",
                        body.encode("utf-8"),
                    )
                ],
            )
        report("done", 100.0, "")
        return out
    except BaseException as exc:
        if save:
            cancelled = type(exc).__name__ == "CancelledError"
            store.finish_run(
                run_id,
                "cancelled" if cancelled else "failed",
                int((time.monotonic() - began) * 1000),
                error=None if cancelled else f"{type(exc).__name__}: {exc}",
            )
        raise
