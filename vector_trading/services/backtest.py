"""Backtest orchestration: alpha -> weights -> the Rust ledger -> stored run (Spec 10)."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from vector_trading import _core
from vector_trading.errors import (
    AlphaNotFoundError,
    ConfigError,
    LookaheadBiasError,
    StoreError,
)
from vector_trading.host import combine, evaluate, get_alpha, load_source, registry, resolve_params
from vector_trading.services import data as data_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.series import downsample
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id

Progress = Callable[[str, float, str], None]


def canonical_json(value: Any) -> str:
    """JSON with sorted keys and no spaces, so equal values give equal text."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def config_key(fields: dict[str, Any]) -> tuple[str, str]:
    """``(config_hash, config_json)``: the sha256 of the canonical JSON of ``fields``."""
    text = canonical_json(fields)
    return hashlib.sha256(text.encode("utf-8")).hexdigest(), text


def params_hash(params: Any) -> str:
    """The first 16 hex characters of the sha256 of the canonical parameters JSON."""
    return hashlib.sha256(canonical_json(params).encode("utf-8")).hexdigest()[:16]


def engine_version() -> str:
    """``vector_trading.__version__``, read when a run starts."""
    import vector_trading

    return str(vector_trading.__version__)


def run_inputs(
    kind: str,
    spec: Any,
    request: dict[str, Any],
    dataset_id: str,
    fingerprint: str,
    profile_id: str,
    profile: Any,
    config: Any,
    risk: Any,
) -> dict[str, Any]:
    """What goes into ``config_hash`` for every kind (Spec 12 section 5.2). The kind, the
    dataset and profile names, the symbols, the end of the range, the sectors and the content
    of the instruments table (only when one is given) are added because they change the result
    too. Callers add parameters or grid, constraint and split."""
    window = request.get("range") or {}
    inputs = {
        "kind": kind,
        "alpha": spec.name,
        "source_sha": spec.source_hash or registry.source_hash(request.get("source") or ""),
        "dataset": dataset_id,
        "data_fingerprint": fingerprint,
        "profile_id": profile_id,
        "profile": profile.to_dict(),
        "config": config.to_dict(),
        "risk": risk.to_dict(),
        "symbols": window.get("symbols"),
        "to": window.get("to"),
        "sectors": request.get("sectors") or None,
        "engine_version": engine_version(),
    }
    table = instruments_service.hash_input(request)
    if table is not None:
        inputs["instruments"] = table
    return inputs


def _iso(value: Any) -> Any:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(value, datetime) else value


def iso_table(
    columns: dict[str, list[Any]] | None, texts: dict[int, _Texts] | None = None
) -> dict[str, list[Any]] | None:
    """``columns`` with every datetime as ISO text and every other value as it is. ``texts``
    keeps the text of each datetime already formatted, by time zone, for the next table."""
    if columns is None:
        return None
    known: dict[int, _Texts] = {} if texts is None else texts
    return {k: _iso_column(values, known) for k, values in columns.items()}


class _Texts(dict[Any, Any]):
    """The ISO text of each datetime of one ``tzinfo`` object, made once per distinct value."""

    def __missing__(self, value: Any) -> Any:
        text = self[value] = _iso(value)
        return text


def _iso_column(values: list[Any], texts: dict[int, _Texts]) -> list[Any]:
    """One column of :func:`iso_table`. A column of only datetimes with one ``tzinfo`` object
    (and ``None``) formats each distinct datetime once: the positions frame repeats each bar
    time once per symbol, and two datetimes with the same ``tzinfo`` object are equal only when
    their dates and clock times are, which is all the text shows. ``texts`` holds these texts by
    the ``id`` of the ``tzinfo``; its datetimes keep that object alive, so the id names no other
    zone. Any other column with a datetime formats value by value; a column without one is
    copied."""
    kinds = set(map(type, values))
    if not any(issubclass(kind, datetime) for kind in kinds):
        return list(values)
    if kinds <= {datetime, type(None)}:
        zones = {id(value.tzinfo) for value in values if value is not None}
        if len(zones) == 1:
            known = texts.setdefault(zones.pop(), _Texts())
            return list(map(known.__getitem__, values))
    return [_iso(value) for value in values]


#: Most points of ``equity_curve`` in a backtest result (Spec 13 section 5).
CURVE_POINTS = 500


def equity_curve(equity: dict[str, list[Any]], max_points: int = CURVE_POINTS) -> list[list[Any]]:
    """``[datetime, equity, drawdown]`` points of an ISO equity table, thinned to at most
    ``max_points``; the first and last points are always kept."""
    columns = {k: equity.get(k, []) for k in ("datetime", "equity", "drawdown")}
    thinned = downsample(columns, "equity", max_points)
    points = zip(thinned["datetime"], thinned["equity"], thinned["drawdown"], strict=True)
    return [list(point) for point in points]


def _period(result: Any) -> dict[str, Any]:
    """``{start, end, bars}`` of the simulated panel."""
    times = result.equity["datetime"]
    return {
        "start": _iso(times[0]) if times else None,
        "end": _iso(times[-1]) if times else None,
        "bars": result.diagnostics["bars"],
    }


def _resolve_combine(settings: Settings, request: dict[str, Any]) -> Any:
    """The blend of a ``combine`` request (``backtest --combine``, Spec 10 section 7). Its
    components are alpha names, loaded again from the alphas directory with the import check
    on; nothing else may choose the code that runs."""
    for key, what in (("source", "an alpha file"), ("params", "alpha parameters")):
        if request.get(key):
            raise ConfigError(f"--combine takes no {what}: the components run with their defaults.")
    if request.get("unsafe_imports"):
        raise ConfigError("--combine runs only alphas that pass the import check.")
    raw = request["combine"]
    weights = combine.parse_combine(raw) if isinstance(raw, str) else combine.weights_of(raw)
    registry.discover_alphas(settings.alphas_dir)
    return combine.combined_spec(weights)


def resolve_alpha(settings: Settings, request: dict[str, Any]) -> Any:
    """The alpha to run: the blend of ``combine`` if given, the unsaved ``source`` if given,
    otherwise the registered file."""
    if request.get("combine") is not None:
        return _resolve_combine(settings, request)
    name = request.get("alpha")
    source = request.get("source")
    unsafe = request.get("unsafe_imports") is True  # set only by a person's own CLI call
    if source:
        found = load_source(source, "<editor>", unsafe_imports=unsafe)
        if not found:
            raise AlphaNotFoundError(
                "the editor text registers no alpha. Decorate a function with @register_alpha."
            )
        chosen = next((s for s in found if s.name == name), found[0])
        return chosen
    if not name:
        raise ConfigError("a backtest needs an 'alpha' name or a 'source'.")
    if name not in registry.ALPHAS:
        registry.discover_alphas(settings.alphas_dir, unsafe_imports=unsafe)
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
    settings: Settings,
    request: dict[str, Any],
    config: _core.BacktestConfig,
    panel: Any = None,
    fingerprint: str | None = None,
) -> int | None:
    """The prefix test of Spec 06 on ``config.check_samples`` bars, before anything is simulated.
    Returns the bars it sampled, or ``None`` when ``config.check`` is off or the panel is too
    short to test. Raises :class:`LookaheadBiasError` when the alpha uses future data. ``panel``
    and ``fingerprint``, when given, are the loaded window of ``request`` and the fingerprint of
    its dataset (see :func:`check.run_check`)."""
    if not config.check:
        return None
    from vector_trading.services import check as check_service

    options = {"samples": config.check_samples, "lookback": False}
    checked = {**request, "check": options}
    if panel is None or fingerprint is None:
        report = check_service.run_check(settings, checked)
    else:
        with check_service.loaded_window(panel, fingerprint):
            report = check_service.run_check(settings, checked)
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


def _reused(store: Store, config_hash: str, params: Any) -> dict[str, Any] | None:
    """The stored result of a succeeded backtest with this hash, marked ``reused``."""
    found = store.find_by_config_hash(config_hash, "backtest")
    if found is None:
        return None
    try:
        body = json.loads(store.get_artifact(found, params_hash(params), "main", "result"))
    except StoreError:
        return None
    if "equity_curve" not in body:
        # A run stored before the field existed: build it from the stored equity series.
        series = store.get_series(found, "equity")
        if series is None:
            return None
        body["equity_curve"] = equity_curve(series)
    return {**body, "run_id": found, "reused": True}


def run_backtest(
    settings: Settings,
    store: Store,
    request: dict[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    run_id: str | None = None,
    reuse: bool = False,
    results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one backtest and store it. Returns ``{run_id, metrics, ...}``.

    With ``reuse`` a stored run is looked up by ``config_hash`` first, and when a succeeded one
    exists its result is returned with ``reused: True`` and nothing runs (Spec 12 section 5.2).
    A ``results`` mapping receives the ``BacktestResult`` as ``"main"`` (the public
    ``backtest()``); the returned dict is the same with or without it.
    """
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or new_run_id()
    began = time.monotonic()
    instruments_service.require_columns(request)
    spec = resolve_alpha(settings, request)
    dataset_id = dataset_for(settings, spec, request)
    profile_id = request.get("profile") or "binance_spot"
    info = data_service.dataset_info(settings, dataset_id)
    save = request.get("save", True)
    version = engine_version()
    report("load", 5.0, dataset_id)
    failure: Exception | None = None
    key: tuple[str, str] | None = None
    try:
        df, trading = window_service.load_window(settings, dataset_id, request)
        profile = profile_service.get_profile(settings, profile_id)
        config = _core.BacktestConfig.from_dict(trading)
        risk = _core.RiskConfig.from_dict(request.get("risk") or {})
        params = resolve_params(spec, request.get("params"))
        inputs = run_inputs(
            "backtest", spec, request, dataset_id, info["fingerprint"], profile_id, profile,
            config, risk,
        )  # fmt: skip
        key = config_key({**inputs, "params": params, "split": None})
    except Exception as exc:  # recorded as the run's failure below
        failure = exc
    if reuse and save and key is not None:
        found = _reused(store, key[0], params)
        if found is not None:
            report("done", 100.0, f"reused run {found['run_id']}")
            return found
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
            config_hash=key[0] if key else None,
            config_json=key[1] if key else None,
            engine_version=version,
        )
    try:
        if failure is not None:
            raise failure
        token.check()
        report("check", 15.0, "look-ahead pre-check")
        token.check()
        check_bars = precheck(settings, request, config, panel=df, fingerprint=info["fingerprint"])
        report("alpha", 25.0, spec.name)
        token.check()
        started = time.monotonic()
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
            instruments=instruments_service.size_rules(request),
            cancel=token,
            sectors=instruments_service.sectors_of(request),
            check_bars=check_bars,
            alpha_name=spec.name,
            params=params,
            data_fingerprint=info["fingerprint"],
        )
        if results is not None:
            results["main"] = result
        report("store", 90.0, "")
        warnings = instruments_service.sector_warnings(request, df["symbol"].to_list())
        diagnostics = {**result.diagnostics, "alpha_ms": alpha_ms}
        texts: dict[int, _Texts] = {}
        series = {
            "equity": iso_table(result.equity, texts),
            "trades": iso_table(result.trades, texts),
            "positions": iso_table(result.positions, texts),
        }
        duration = int((time.monotonic() - began) * 1000)
        out = {
            "run_id": run_id,
            "alpha": spec.name,
            "alpha_name": result.alpha_name,
            "dataset": dataset_id,
            "profile": profile_id,
            "params": result.params,
            "data_fingerprint": result.data_fingerprint,
            "engine_version": version,
            "currency": profile.currency,
            "period": _period(result),
            "metrics": result.metrics,
            "trades_count": int(result.metrics["trades"] or 0),
            "diagnostics": diagnostics,
            "events": result.events,
            "equity_curve": equity_curve(series["equity"] or {}),
            "assumptions": [*result.assumptions(), *warnings],
            "duration_ms": duration,
            "saved": bool(save),
            "equity": series["equity"] if not save else None,
        }
        if warnings:
            out["warnings"] = warnings
        if save:
            body = canonical_json({k: v for k, v in out.items() if k != "equity"})
            store.finish_run(
                run_id,
                "succeeded",
                duration,
                metrics=result.metrics,
                diagnostics=diagnostics,
                events=result.events,
                series={k: v for k, v in series.items() if v is not None},
                artifacts=[(params_hash(params), "main", "result", "json", body.encode("utf-8"))],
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
