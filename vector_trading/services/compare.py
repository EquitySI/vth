"""``compare``: raw, risk-managed and benchmark backtests on the same data (Spec 09 section 7)."""

from __future__ import annotations

from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError
from vector_trading.host import evaluate
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import profiles as profile_service
from vector_trading.services.backtest import Progress
from vector_trading.services.settings import Settings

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


def compare_backtest(
    settings: Settings,
    request: dict[str, Any],
    benchmark: str | None = None,
    cancel: Any = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Run the alpha raw and managed, and a benchmark, on one panel. Nothing is stored."""
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    spec = backtest_service.resolve_alpha(settings, request)
    dataset_id = backtest_service.dataset_for(settings, spec, request)
    window = request.get("range") or {}
    report("load", 5.0, dataset_id)
    df = data_service.load_panel(
        settings, dataset_id, window.get("symbols"), window.get("from"), window.get("to")
    )
    profile = profile_service.get_profile(settings, request.get("profile") or "binance_spot")
    config = _core.BacktestConfig.from_dict(request.get("config") or {})
    user_risk = dict(request.get("risk") or {})
    raw_risk = {k: v for k, v in user_risk.items() if k in MANDATE}
    sectors = request.get("sectors") or None
    report("alpha", 20.0, spec.name)
    weights = evaluate(spec, df, request.get("params"))
    variants: dict[str, Any] = {}
    plan: list[tuple[str, Any, dict[str, Any]]] = [
        ("raw", weights, raw_risk),
        ("managed", weights, user_risk),
    ]
    symbols = sorted(set(df["symbol"].to_list()))
    chosen = benchmark or ("equal_weight" if len(symbols) > 1 else f"buy_hold:{symbols[0]}")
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
            cancel=token,
            sectors=sectors if name != "benchmark" else None,
        )
        variants[name] = {
            "metrics": result.metrics,
            "diagnostics": result.diagnostics,
            "events": result.events,
        }
    report("done", 100.0, "")
    return {
        "alpha": spec.name,
        "dataset": dataset_id,
        "profile": request.get("profile") or "binance_spot",
        "benchmark": chosen,
        "variants": variants,
    }
