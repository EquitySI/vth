"""Callable alphas of the Python API (Spec 10 section 2).

A function ``alpha(df, **params)``, such as the blend :func:`combine_alphas` returns, runs in
``backtest()``, ``compare()`` and ``BacktestEngine.run()`` with the look-ahead pre-check off
(``check=False`` in the backtest config) and stores nothing. The pre-check runs an alpha again in
a fresh process from its file, and a callable has none (Spec 06 section 3.7), so with the check
on a callable is refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError
from vector_trading.host import evaluate, registry
from vector_trading.services import data as data_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings

CHECKED = (
    "a callable alpha runs only with the look-ahead pre-check off: the check runs the alpha "
    "again in a fresh process from its file, and a callable has no file. Give "
    "config={'check': False} (or BacktestConfig(check=False)) to run it unchecked; nothing is "
    "stored. To run it checked, give a registered alpha name: register the function with "
    "@register_alpha in a file of the alphas directory."
)


def is_callable(alpha: Any) -> bool:
    """True for a plain callable: not a name, an ``AlphaSpec`` or a blend mapping."""
    named = isinstance(alpha, str | registry.AlphaSpec | Mapping)
    return callable(alpha) and not named


def spec_of(alpha: Any, params: Mapping[str, Any] | None, config: dict[str, Any]) -> Any:
    """The callable ``alpha`` as an :class:`AlphaSpec` without declared parameters, called with
    ``params`` as keyword arguments. Raises :class:`ConfigError` when ``config`` (the backtest
    config of the run) has the check on."""
    if _core.BacktestConfig.from_dict(config).check:
        raise ConfigError(CHECKED)
    values = dict(params or {})

    def run(df: Any) -> Any:
        return alpha(df, **values)

    name = getattr(alpha, "__name__", None) or type(alpha).__name__
    return registry.AlphaSpec(
        name=str(name),
        description="a callable of the Python API",
        fn=run,
        params=[],
    )


def backtest(settings: Settings, request: dict[str, Any], spec: Any) -> Any:
    """The ``BacktestResult`` of the callable ``spec`` (from :func:`spec_of`) on the request's
    dataset, profile, config, risk and instruments, unchecked and not stored."""
    instruments_service.require_columns(request)
    dataset_id = str(request["dataset"])
    df, trading = window_service.load_window(settings, dataset_id, request)
    weights = evaluate(spec, df)
    return _core.simulate(
        df,
        weights,
        profile_service.get_profile(settings, request.get("profile") or "binance_spot"),
        config=_core.BacktestConfig.from_dict(trading),
        risk=_core.RiskConfig.from_dict(request.get("risk") or {}),
        instruments=instruments_service.size_rules(request),
        sectors=instruments_service.sectors_of(request),
        alpha_name=spec.name,
        params={},
        data_fingerprint=data_service.dataset_info(settings, dataset_id)["fingerprint"],
    )
