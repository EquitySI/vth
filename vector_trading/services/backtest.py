"""Backtest orchestration: alpha -> weights -> the Rust ledger -> stored run (Spec 10)."""

from __future__ import annotations

import ast
import hashlib
import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from vector_trading import _core, ta
from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.host import combine, evaluate, get_alpha, load_source, registry, resolve_params
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import ohlcv, parity, universe
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.run_reuse import never_reuse as never_reuse
from vector_trading.services.run_reuse import unsafe_run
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
    run_id: str = "",
) -> dict[str, Any]:
    """What goes into ``config_hash`` for every kind (Spec 12 section 5.2). The kind, the
    dataset and profile names, the symbols, the instant of the end, the sectors and the content
    of the instruments table (only when one is given) are added because they change the result
    too, and so do the custom operators (:func:`operator_identity`, made unique by ``run_id``
    when their source cannot be identified). Callers add parameters or grid, constraint and
    split."""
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
        "to": window_service.end_instant(window),
        "sectors": request.get("sectors") or None,
        "engine_version": engine_version(),
        "operators": operator_identity(run_id)[0],
    }
    table = instruments_service.hash_input(request)
    if table is not None:
        inputs["instruments"] = table
    return inputs


#: The names of ``vector_trading`` a source may use and keep its operators identified.
ALPHA_API = frozenset({"ta", "register_alpha", "register_ta", "DataFrame", "Series"})
_PURE = frozenset({"math", "typing", "__future__"})
#: Builtins that reach an attribute or a name the walk cannot follow.
_REACH = frozenset(
    {"getattr", "setattr", "delattr", "hasattr", "vars", "globals", "locals", "eval", "exec",
     "compile", "open", "__import__"}
)  # fmt: skip
_WALKED: dict[str, str | None] = {}
#: How an imported name may be used: ``ta`` to call operators, a class freely, a function as is.
_KIND = {"ta": "ta", "Series": "class", "DataFrame": "class"}


def _is_operator(name: str) -> bool:
    return name.startswith(("ts_", "cs_", "tf_", "cdl_")) or name in ta.__all__


def _bindings(tree: ast.AST) -> tuple[dict[str, str], str | None]:
    """``{name: "root" | "ta" | "op" | "api"}`` bound by the imports of ``tree``, or a problem."""
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] in _PURE:
                    continue
                if a.name not in ("vector_trading", "vector_trading.ta"):
                    return bound, f"it imports {a.name}"
                if a.asname and a.name == "vector_trading.ta":
                    bound[a.asname] = "ta"
                else:
                    bound[a.asname or "vector_trading"] = "root"
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                return bound, "it uses a relative import"
            if module.split(".")[0] in _PURE:
                continue
            for a in node.names:
                name = a.asname or a.name
                ta_api = module == "vector_trading.ta" and a.name in ("register_ta", "Series")
                if ta_api or (module == "vector_trading" and a.name in ALPHA_API):
                    bound[name] = _KIND.get(a.name, "api")
                elif module == "vector_trading.ta" and _is_operator(a.name):
                    bound[name] = "op"
                else:
                    return bound, f"it imports {module}.{a.name}"
    return bound, None


def operator_source_problem(source: str) -> str | None:
    """Why a source reaches past the alpha API (what no digest covers), or ``None``: only the
    names of :data:`ALPHA_API`, ``ta`` to call operators, operators called; nothing else."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return "it cannot be parsed"
    bound, problem = _bindings(tree)
    if problem:
        return problem
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in _REACH:
            return f"it uses {node.id}"
        if isinstance(node, ast.Name) and node.id in bound:
            if not isinstance(node.ctx, ast.Load):
                return f"it rebinds {node.id}"
            problem = _use(node, bound[node.id], parents)
            if problem:
                return problem
    return None


def _use(node: ast.AST, kind: str, parents: dict[ast.AST, ast.AST]) -> str | None:
    """A problem with one use of an imported name of kind ``root``, ``ta``, ``op`` or ``api``."""
    up = parents.get(node)
    if kind == "class":
        return None
    if kind == "api":
        return f"it reads {ast.unparse(up)}" if isinstance(up, ast.Attribute) else None
    if kind == "op":
        ok = isinstance(up, ast.Call) and up.func is node
        return None if ok else f"it uses the operator {ast.unparse(node)} as a value"
    if not isinstance(up, ast.Attribute) or up.value is not node:
        return f"it uses {ast.unparse(node)} as a value"
    if kind == "root":
        if up.attr not in ALPHA_API:
            return f"it reads {ast.unparse(up)}"
        return _use(up, _KIND.get(up.attr, "api"), parents)
    if up.attr in ("register_ta", "Series"):
        return _use(up, _KIND.get(up.attr, "api"), parents)
    if up.attr == "CUSTOM" and _guard(up, parents.get(up)):
        return None
    if _is_operator(up.attr):
        return _use(up, "op", parents)
    return f"it reads {ast.unparse(up)}"


def _guard(node: ast.AST, up: ast.AST | None) -> bool:
    """``"ts_x" (not) in ta.CUSTOM``: the guard before ``register_ta``, which refuses a name."""
    ops = isinstance(up, ast.Compare) and up.comparators == [node] and up.ops
    word = isinstance(up, ast.Compare) and isinstance(up.left, ast.Constant) and up.left.value
    in_ = all(isinstance(o, ast.In | ast.NotIn) for o in ops or ())
    return bool(ops) and isinstance(word, str) and in_


def _operators_problem(
    rows: list[tuple[str, str | None, set[str]]], loaded: dict[str, Any]
) -> str | None:
    for name, digest, made in rows:
        if digest is None:
            return f"custom operator {name} was not made by a checked load of an alpha file"
        if len(made) > 1:
            return f"custom operator {name} was created from two different sources in this process"
    for digest, (filename, source, unsafe) in sorted(loaded.items()):
        name = Path(filename).name
        if unsafe:
            return f"{name} was loaded with --unsafe-imports"
        if digest not in _WALKED:
            _WALKED[digest] = operator_source_problem(source)
        if _WALKED[digest]:
            return f"{name} may read or change past the custom operators: {_WALKED[digest]}"
    return None


def operator_identity(run_id: str = "") -> tuple[Any, str | None]:
    """``(value, problem)`` for ``config_hash`` (Spec 12 5.2): ``[[name, digest of the source
    that created it]]`` and ``None``; else ``{"unidentified": why, "run": run_id}`` (unique)
    and why. An error counts as unidentified. It reads only the loads recorded in memory."""
    try:
        rows, loaded = registry.operator_sources()
        problem = _operators_problem(rows, loaded) if rows else None
    except Exception as exc:  # never reuse on an error
        rows, problem = [], f"building the custom operator identity failed ({type(exc).__name__})"
    if problem is None:
        return [[name, digest] for name, digest, _ in rows], None
    return {"unidentified": problem, "run": run_id}, problem


def operators_changed(before: Any, run_id: str) -> str | None:
    """Why the custom operator set after a run is not the one ``before`` it, or ``None``."""
    if not isinstance(before, list):
        return None
    after, problem = operator_identity(run_id)
    if after == before:
        return None
    if problem is None:
        moved = {(n, d) for n, d in before} ^ {(n, d) for n, d in after}
        problem = "added, removed or replaced: " + ", ".join(sorted({n for n, _ in moved}))
    return (
        f"the custom operator set changed during the run ({problem}); its config_hash names the "
        "set at the start of the run, and it is never reused"
    )


def operators_problem(inputs: dict[str, Any] | None) -> str | None:
    """Why a run with these ``run_inputs`` cannot be reused, or ``None``."""
    value = (inputs or {}).get("operators")
    return str(value["unidentified"]) if isinstance(value, dict) else None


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


def _period(result: Any, equity: dict[str, list[Any]] | None) -> dict[str, Any]:
    """``{start, end, bars}`` of the simulated panel; ``equity`` is its ISO equity table."""
    times = (equity or {}).get("datetime") or []
    return {
        "start": times[0] if times else None,
        "end": times[-1] if times else None,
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
        universe.check_fit(settings, spec.data, request.get("profile") or "binance_spot")
        return ohlcv.build_for_alpha(settings, spec.name, spec.data)
    require_data(spec, request)
    raise ConfigError("a run needs a 'dataset'.")  # unreachable: require_data raised


def _reused(store: Store, config_hash: str, params: Any) -> dict[str, Any] | None:
    """The stored result of a succeeded backtest with this hash, marked ``reused``."""
    found = store.find_by_config_hash(config_hash, "backtest")
    if found is None:
        return None
    try:
        if never_reuse(store.get_run(found)):
            return None
        body = json.loads(store.get_artifact(found, params_hash(params), "main", "result"))
    except Exception:  # an unreadable run is never reused
        return None
    if "equity_curve" not in body:
        # A run stored before the field existed: build it from the stored equity series.
        series = store.get_series(found, "equity")
        if series is None:
            return None
        body["equity_curve"] = equity_curve(series)
    return {**body, "run_id": found, "reused": True}


def leg_weights(
    settings: Settings,
    spec: Any,
    request: dict[str, Any],
    config: Any,
    df: Any,
    fingerprint: str,
    params: dict[str, Any],
    token: Any,
    report: Progress = lambda stage, percent, label: None,
) -> tuple[int | None, Any, int]:
    """``(check_bars, weights, alpha_ms)`` of one alpha: pre-check, weights, proof."""
    fresh: dict[str, Any] = {}  # the weights of the check's fresh full run
    check_bars = check_service.precheck(settings, request, config, df, fingerprint, token, fresh)
    report("alpha", 25.0, spec.name)
    token.check()
    started = time.monotonic()
    weights = evaluate(spec, df, params)
    alpha_ms = int((time.monotonic() - started) * 1000)
    parity.verify_run(df, weights, fresh)  # the checked weights, or it fails
    return check_bars, weights, alpha_ms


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
    A run with ``unsafe_imports`` always runs and is stored with the never-reuse mark.
    A ``results`` mapping receives the ``BacktestResult`` as ``"main"`` (the public
    ``backtest()``); the returned dict is the same with or without it.
    """
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or new_run_id()
    began = time.monotonic()
    version_run: Any = None
    if request.get("strategy"):
        from vector_trading.services import strategy_run  # it imports this module

        version_run, request = strategy_run.resolve(settings, request)
    instruments_service.require_columns(request)
    spec = version_run or resolve_alpha(settings, request)
    dataset_id = dataset_for(settings, spec, request)
    profile_id = request.get("profile") or "binance_spot"
    info = data_service.dataset_info(settings, dataset_id)
    save = request.get("save", True)
    version = engine_version()
    report("load", 5.0, dataset_id)
    failure: Exception | None = None
    key: tuple[str, str] | None = None
    inputs: dict[str, Any] | None = None
    try:
        profile = (
            version_run.profile
            if version_run
            else profile_service.get_profile(settings, profile_id)
        )
        df, trading = window_service.load_window(settings, dataset_id, request, profile)
        config = _core.BacktestConfig.from_dict(trading)
        risk = _core.RiskConfig.from_dict(request.get("risk") or {})
        params = {} if version_run else resolve_params(spec, request.get("params"))
        inputs = run_inputs(
            "backtest", spec, request, dataset_id, info["fingerprint"], profile_id, profile,
            config, risk, run_id,
        )  # fmt: skip
        key = config_key({**inputs, "params": params, "split": None})
    except Exception as exc:  # recorded as the run's failure below
        failure = exc
    if reuse and save and key is not None and unsafe_run(request) is None:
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
        if version_run:  # every member is checked and evaluated, then netted
            check_bars, weights, alpha_ms, parts = version_run.weigh(
                settings, request, config, df, info["fingerprint"], token
            )
        else:
            check_bars, weights, alpha_ms = leg_weights(
                settings, spec, request, config, df, info["fingerprint"], params, token, report
            )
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
        changed = operators_changed((inputs or {}).get("operators"), run_id) or unsafe_run(request)
        if changed:
            diagnostics["reuse"] = f"never: {changed}"
        texts: dict[int, _Texts] = {}
        series = {
            "equity": iso_table(result.equity, texts),
            "trades": iso_table(result.trades, texts),
            "positions": iso_table(result.positions, texts),
            "weights": iso_table(result.weights, texts),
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
            "period": _period(result, series["equity"]),
            "metrics": result.metrics,
            "trades_count": int(result.metrics["trades"] or 0),
            "diagnostics": diagnostics,
            "events": result.events,
            "equity_curve": equity_curve(series["equity"] or {}),
            "assumptions": [
                *result.assumptions(),
                *universe.assumptions(settings, spec, profile_id, request),
                *warnings,
            ],
            "duration_ms": duration,
            "saved": bool(save),
            "equity": series["equity"] if not save else None,
        }
        if version_run:
            out.update(version_run.results(df, parts, result, float(config.initial_cash)))
        if warnings:
            out["warnings"] = warnings
        if changed or operators_problem(inputs):
            out["not_reused"] = changed or operators_problem(inputs)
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
