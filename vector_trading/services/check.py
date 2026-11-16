"""The prefix (causality) test of Spec 06: an alpha must give the same weight at a bar whether
or not later bars exist."""

from __future__ import annotations

from typing import Any

from vector_trading.host import evaluate
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings


def check_alpha(
    settings: Settings,
    request: dict[str, Any],
    cut_fractions: tuple[float, ...] = (0.5, 0.8),
) -> dict[str, Any]:
    """Evaluate the alpha on the full panel and on prefixes of it and compare the shared rows."""
    spec = backtest_service.resolve_alpha(settings, request)
    dataset = backtest_service.dataset_for(settings, spec, request)
    window = request.get("range") or {}
    full = data_service.load_panel(
        settings, dataset, window.get("symbols"), window.get("from"), window.get("to")
    )
    params = request.get("params")
    w_full = evaluate(spec, full, params).to_list()
    keys_full = list(zip(full["symbol"].to_list(), full["datetime"].to_list(), strict=True))
    index = {key: i for i, key in enumerate(keys_full)}
    times = sorted(set(full["datetime"].to_list()))
    mismatches: list[dict[str, Any]] = []
    checked = 0
    for fraction in cut_fractions:
        cut = times[max(1, int(len(times) * fraction)) - 1]
        prefix = full.slice_time(end=cut)
        w_cut = evaluate(spec, prefix, params).to_list()
        keys = zip(prefix["symbol"].to_list(), prefix["datetime"].to_list(), strict=True)
        for key, value in zip(keys, w_cut, strict=True):
            other = w_full[index[key]]
            checked += 1
            same = (value is None and other is None) or (
                value is not None and other is not None and abs(value - other) <= 1e-9
            )
            if not same and len(mismatches) < 10:
                mismatches.append(
                    {
                        "symbol": key[0],
                        "datetime": str(key[1]),
                        "with_future": other,
                        "without": value,
                    }
                )
    return {
        "alpha": spec.name,
        "causal": not mismatches,
        "rows_checked": checked,
        "cuts": list(cut_fractions),
        "mismatches": mismatches,
        "message": (
            "No look-ahead found: weights do not change when later bars are removed."
            if not mismatches
            else "The alpha uses future data: its weights change when later bars are removed. "
            "Look for whole-column statistics, negative shifts or cumulative sums."
        ),
    }
