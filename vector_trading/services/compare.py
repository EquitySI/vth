"""``compare``: raw, risk-managed and benchmark backtests on the same data (Spec 09 section 7).

The alpha gets the look-ahead pre-check and the parity check of ``backtest`` (Spec 06 sections 3
and 3.6) before anything is simulated, unless ``check`` is off in the config (``--no-check``).
"""

from __future__ import annotations

import io
import time
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import ConfigError
from vector_trading.host import resolve_params
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.backtest import Progress
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id

#: The only risk fields the raw variant keeps: the mandate.
MANDATE = ("position_mode", "max_gross_leverage")


def _benchmark_weights(df: Any, benchmark: str) -> Any:
    if benchmark == "equal_weight":
        return df["close"] * 0.0 + 1.0
    if benchmark.startswith("buy_hold:"):
        symbol = benchmark.split(":", 1)[1]
        if symbol not in set(df["symbol"].to_list()):
            raise ConfigError(f"benchmark symbol '{symbol}' is not in the panel.")
        return df["symbol"].isin([symbol]).astype("float")
    raise ConfigError(
        f"benchmark '{benchmark}' is unknown. Use equal_weight, buy_hold:SYMBOL or none."
    )


def _parquet(columns: dict[str, list[Any]]) -> bytes:
    """A table as Parquet with zstd compression (the ``parquet+zstd`` artifact format)."""
    buffer = io.BytesIO()
    pl.DataFrame(columns).write_parquet(buffer, compression="zstd")
    return buffer.getvalue()


def compare_backtest(
    settings: Settings,
    request: dict[str, Any],
    benchmark: str | None = None,
    cancel: Any = None,
    progress: Progress | None = None,
    store: Store | None = None,
    results: dict[str, Any] | None = None,
    spec: Any = None,
) -> dict[str, Any]:
    """Run the alpha raw and managed, and a benchmark, on one panel, after the look-ahead
    pre-check of ``backtest`` (``LookaheadBiasError`` when it fails; skipped with ``check`` off).

    With a ``store`` the comparison is stored as one run of kind ``compare``: its ``raw``,
    ``managed`` and ``benchmark`` variants are artifacts (Spec 12 section 5.3), each a ``result``
    JSON and its ``equity``, ``trades`` and ``positions`` tables. Without one nothing is stored.
    A ``results`` mapping receives each variant's ``BacktestResult`` by variant name (the public
    ``compare()``); the returned dict is the same with or without it. A ``spec`` is the alpha
    already resolved (a callable of the Python API, ``services/callable_run.py``), run instead
    of the one the request names; it is given only without a ``store``.
    """
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    began = time.monotonic()
    instruments_service.require_columns(request)
    spec = spec or backtest_service.resolve_alpha(settings, request)
    dataset_id = backtest_service.dataset_for(settings, spec, request)
    profile_id = request.get("profile") or "binance_spot"
    report("load", 5.0, dataset_id)
    profile = profile_service.get_profile(settings, profile_id)
    df, trading = window_service.load_window(settings, dataset_id, request, profile)
    config = _core.BacktestConfig.from_dict(trading)
    user_risk = dict(request.get("risk") or {})
    raw_risk = {k: v for k, v in user_risk.items() if k in MANDATE}
    sectors = instruments_service.sectors_of(request)
    symbols = sorted(set(df["symbol"].to_list()))
    chosen = benchmark or ("equal_weight" if len(symbols) > 1 else f"buy_hold:{symbols[0]}")
    run_id: str | None = None
    params = resolve_params(spec, request.get("params"))
    tag = backtest_service.params_hash(params)
    info = data_service.dataset_info(settings, dataset_id)
    if store is not None:
        run_id = new_run_id()
        inputs = backtest_service.run_inputs(
            "compare", spec, request, dataset_id, info["fingerprint"], profile_id, profile,
            config, _core.RiskConfig.from_dict(user_risk), run_id,
        )  # fmt: skip
        key = backtest_service.config_key(
            {**inputs, "params": params, "split": None, "benchmark": chosen}
        )
        store.create_run(
            run_id, "compare", {**request, "benchmark": chosen}, alpha=spec.name,
            source_hash=inputs["source_sha"], dataset=dataset_id,
            dataset_fingerprint=info["fingerprint"], profile=profile_id, config_hash=key[0],
            config_json=key[1], engine_version=inputs["engine_version"],
        )  # fmt: skip
    try:
        token.check()
        report("check", 10.0, "look-ahead pre-check")
        check_bars, weights, _ = backtest_service.leg_weights(
            settings, spec, request, config, df, info["fingerprint"], params, token, report
        )
        variants, tables = _simulate_variants(
            df, request, weights, check_bars, profile, config, user_risk, raw_risk, sectors,
            chosen, token, report, results,
        )  # fmt: skip
        result: dict[str, Any] = {
            "alpha": spec.name,
            "dataset": dataset_id,
            "profile": profile_id,
            "benchmark": chosen,
            "variants": variants,
        }
        warnings = instruments_service.sector_warnings(request, symbols)
        if warnings:
            result["warnings"] = warnings
        if store is not None and run_id is not None:
            artifacts = []
            for name, body in variants.items():
                text = backtest_service.canonical_json(body).encode("utf-8")
                artifacts.append((tag, name, "result", "json", text))
                for kind, columns in tables[name].items():
                    artifacts.append((tag, name, kind, "parquet+zstd", _parquet(columns)))
            managed = variants["managed"]
            store.finish_run(
                run_id,
                "succeeded",
                int((time.monotonic() - began) * 1000),
                metrics=managed["metrics"],
                diagnostics={
                    **managed["diagnostics"],
                    "benchmark": chosen,
                    "variants": list(variants),
                },
                events=managed["events"],
                artifacts=artifacts,
            )
            result = {"run_id": run_id, "params_hash": tag, **result}
        report("done", 100.0, "")
        return result
    except BaseException as exc:
        if store is not None and run_id is not None:
            cancelled = type(exc).__name__ == "CancelledError"
            store.finish_run(
                run_id,
                "cancelled" if cancelled else "failed",
                int((time.monotonic() - began) * 1000),
                error=None if cancelled else f"{type(exc).__name__}: {exc}",
            )
        raise


def _simulate_variants(
    df: Any,
    request: dict[str, Any],
    weights: Any,
    check_bars: int | None,
    profile: Any,
    config: Any,
    user_risk: dict[str, Any],
    raw_risk: dict[str, Any],
    sectors: Any,
    chosen: str,
    token: Any,
    report: Progress,
    results: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, list[Any]]]]]:
    """``(variants, tables)``: each variant's metrics, diagnostics and events, and its tables.
    ``weights`` are the alpha's checked weights; ``check_bars`` goes to the alpha's variants."""
    sizes = instruments_service.size_rules(request)
    variants: dict[str, Any] = {}
    tables: dict[str, dict[str, dict[str, list[Any]]]] = {}
    plan: list[tuple[str, Any, dict[str, Any]]] = [
        ("raw", weights, raw_risk),
        ("managed", weights, user_risk),
    ]
    if chosen != "none":
        plan.append(("benchmark", _benchmark_weights(df, chosen), raw_risk))
    for i, (name, w, risk) in enumerate(plan):
        token.check()
        report("simulate", 30.0 + 20.0 * i, name)
        result = _core.simulate(
            df,
            w,
            profile,
            config=config,
            risk=_core.RiskConfig.from_dict(risk),
            instruments=sizes,
            cancel=token,
            sectors=sectors if name != "benchmark" else None,
            check_bars=check_bars if name != "benchmark" else None,
        )
        if results is not None:
            results[name] = result
        variants[name] = {
            "metrics": result.metrics,
            "diagnostics": result.diagnostics,
            "events": result.events,
        }
        tables[name] = {
            kind: table
            for kind, table in (
                ("equity", backtest_service.iso_table(result.equity)),
                ("trades", backtest_service.iso_table(result.trades)),
                ("positions", backtest_service.iso_table(result.positions)),
            )
            if table is not None
        }
    return variants, tables
