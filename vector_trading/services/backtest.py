"""Backtest orchestration: alpha -> weights -> the Rust ledger -> stored run (Spec 10)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from vector_trading import _core
from vector_trading.errors import AlphaNotFoundError, ConfigError, LookaheadBiasError
from vector_trading.host import evaluate, get_alpha, load_source, registry, resolve_params
from vector_trading.services import data as data_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

Progress = Callable[[str, float, str], None]


def _iso(value: Any) -> Any:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(value, datetime) else value


def _table(columns: dict[str, list[Any]] | None) -> dict[str, list[Any]] | None:
    if columns is None:
        return None
    return {k: [_iso(v) for v in values] for k, values in columns.items()}


def _period(result: Any) -> dict[str, Any]:
    """``{start, end, bars}`` of the simulated panel."""
    times = result.equity["datetime"]
    return {
        "start": _iso(times[0]) if times else None,
        "end": _iso(times[-1]) if times else None,
        "bars": result.diagnostics["bars"],
    }


def resolve_alpha(settings: Settings, request: dict[str, Any]) -> Any:
    """The alpha to run: the unsaved ``source`` if given, otherwise the registered file."""
    name = request.get("alpha")
    source = request.get("source")
    if source:
        found = load_source(source, "<editor>")
        if not found:
            raise AlphaNotFoundError(
                "the editor text registers no alpha. Decorate a function with @register_alpha."
            )
        chosen = next((s for s in found if s.name == name), found[0])
        return chosen
    if not name:
        raise ConfigError("a backtest needs an 'alpha' name or a 'source'.")
    if name not in registry.ALPHAS:
        registry.discover_alphas(settings.alphas_dir)
    return get_alpha(name)


def require_data(spec: Any, request: dict[str, Any]) -> None:
    """Refuse early (before a job starts) a run that names no dataset and has no data recipe."""
    if not request.get("dataset") and not getattr(spec, "data", None):
        raise ConfigError(
            "a run needs a 'dataset'. Pick one, or give the alpha a data recipe (data=...) so it "
            "builds its own from the OHLCV store."
        )


def dataset_for(settings: Settings, spec: Any, request: dict[str, Any]) -> str:
    """The dataset a run reads. A named dataset is used as it is; without one the alpha's data
    recipe is built from the OHLCV store (an up to date panel, reused while nothing changed)."""
    named = request.get("dataset")
    if named:
        return str(named)
    if getattr(spec, "data", None):
        from vector_trading.services import ohlcv

        return ohlcv.build_for_alpha(settings, spec.name, spec.data)
    require_data(spec, request)
    raise ConfigError("a run needs a 'dataset'.")  # unreachable: require_data raised


def precheck(
    settings: Settings, request: dict[str, Any], config: _core.BacktestConfig
) -> int | None:
    """The prefix test of Spec 06 on ``config.check_samples`` bars, before anything is simulated.
    Returns the bars it sampled, or ``None`` when ``config.check`` is off or the panel is too
    short to test. Raises :class:`LookaheadBiasError` when the alpha uses future data."""
    if not config.check:
        return None
    from vector_trading.services import check as check_service

    options = {"samples": config.check_samples, "lookback": False}
    report = check_service.run_check(settings, {**request, "check": options})
    if report.prefix_status == "FAIL":
        bad = report.prefix_mismatches[0]
        raise LookaheadBiasError(
            "Look-ahead pre-check: FAIL. The alpha uses future data: at "
            f"{bad.datetime} the weight of {bad.symbol} is {bad.full_value} with the later "
            f"bars and {bad.prefix_value} without them. Look for whole-column statistics, "
            "negative shifts or a custom operator that normalizes by the full sample; the "
            "check command lists every mismatch, and --no-check skips the pre-check."
        )
    if report.prefix_status != "PASS":
        return None
    return config.check_samples


def run_backtest(
    settings: Settings,
    store: Store,
    request: dict[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Run one backtest and store it. Returns ``{run_id, metrics, ...}``."""
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or "r_" + uuid.uuid4().hex[:8]
    began = time.monotonic()
    spec = resolve_alpha(settings, request)
    dataset_id = dataset_for(settings, spec, request)
    profile_id = request.get("profile") or "binance_spot"
    info = data_service.dataset_info(settings, dataset_id)
    save = request.get("save", True)
    if save:
        store.create_run(
            run_id,
            "backtest",
            request,
            alpha=spec.name,
            source_hash=spec.source_hash or registry.source_hash(request.get("source") or ""),
            dataset=dataset_id,
            dataset_fingerprint=info["fingerprint"],
            profile=profile_id,
        )
    try:
        report("load", 5.0, dataset_id)
        token.check()
        df, trading = window_service.load_window(settings, dataset_id, request)
        profile = profile_service.get_profile(settings, profile_id)
        config = _core.BacktestConfig.from_dict(trading)
        risk = _core.RiskConfig.from_dict(request.get("risk") or {})
        report("check", 15.0, "look-ahead pre-check")
        token.check()
        check_bars = precheck(settings, request, config)
        report("alpha", 25.0, spec.name)
        token.check()
        started = time.monotonic()
        params = resolve_params(spec, request.get("params"))
        weights = evaluate(spec, df, params)
        alpha_ms = int((time.monotonic() - started) * 1000)
        report("simulate", 55.0, f"alpha evaluated in {alpha_ms} ms")
        token.check()
        result = _core.simulate(
            df,
            weights,
            profile,
            config=config,
            risk=risk,
            cancel=token,
            sectors=request.get("sectors") or None,
            check_bars=check_bars,
        )
        report("store", 90.0, "")
        diagnostics = {**result.diagnostics, "alpha_ms": alpha_ms}
        series = {
            "equity": _table(result.equity),
            "trades": _table(result.trades),
            "positions": _table(result.positions),
        }
        duration = int((time.monotonic() - began) * 1000)
        if save:
            store.finish_run(
                run_id,
                "succeeded",
                duration,
                metrics=result.metrics,
                diagnostics=diagnostics,
                events=result.events,
                series={k: v for k, v in series.items() if v is not None},
            )
        report("done", 100.0, "")
        return {
            "run_id": run_id,
            "alpha": spec.name,
            "dataset": dataset_id,
            "profile": profile_id,
            "params": params,
            "currency": profile.currency,
            "period": _period(result),
            "metrics": result.metrics,
            "trades_count": int(result.metrics["trades"] or 0),
            "diagnostics": diagnostics,
            "assumptions": result.assumptions(),
            "duration_ms": duration,
            "saved": bool(save),
            "equity": series["equity"] if not save else None,
        }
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
