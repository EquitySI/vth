"""Parameter optimization with a train/test split (Spec 12).

The alpha is evaluated once per parameter combination on the whole panel (so indicators are warm
at the split), the ledger runs on the training period and on the test period with fresh cash,
and combinations are ranked by their **training** objective only. Test metrics are reported,
never used to choose. ``rank_correlation`` and friends say how far the ranking holds out of
sample.
"""

from __future__ import annotations

import ast
import itertools
import math
import operator
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError
from vector_trading.host import evaluate
from vector_trading.host.registry import AlphaSpec, ParamSpec
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id

Progress = Callable[[str, float, str], None]
Combo = dict[str, Any]

OBJECTIVES = (
    "sharpe_ratio",
    "sortino_ratio",
    "calmar_ratio",
    "total_return",
    "cagr",
    "profit_factor",
    "win_rate",
)


# ---- grid ------------------------------------------------------------------------------------


def _scalar(text: str) -> Any:
    low = text.strip().lower()
    if low in ("true", "false"):
        return low == "true"
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            continue
    return text.strip().strip("'\"")


def parse_values(spec: Any) -> list[Any]:
    """Values of one parameter: a list, ``[1,2,3]``, ``8..16:2``, ``1.5..2.5:0.5`` or a single
    value."""
    if isinstance(spec, (list, tuple)):
        return list(spec)
    if not isinstance(spec, str):
        return [spec]
    text = spec.strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [_scalar(p) for p in inner.split(",")] if inner else []
    if ".." in text:
        head, _, step_text = text.partition(":")
        low_text, _, high_text = head.partition("..")
        try:
            low, high = _scalar(low_text), _scalar(high_text)
            step = _scalar(step_text) if step_text else 1
        except ValueError as exc:
            raise ConfigError(
                f"range '{spec}' is not valid. Use low..high:step, e.g. 8..16:2."
            ) from exc
        if not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in (low, high, step)
        ):
            raise ConfigError(f"range '{spec}' needs numbers. Use low..high:step, e.g. 8..16:2.")
        if step <= 0 or high < low:
            raise ConfigError(
                f"range '{spec}' is empty or has a step <= 0. Use low <= high and step > 0."
            )
        count = math.floor((high - low) / step + 1e-9) + 1
        values = [low + i * step for i in range(count)]
        if all(isinstance(v, int) for v in (low, high, step)):
            return [int(v) for v in values]
        return [round(float(v), 12) for v in values]
    return [_scalar(text)]


def _convert(param: ParamSpec, value: Any) -> Any:
    try:
        if param.type == "int":
            if isinstance(value, bool) or float(value) != int(float(value)):
                raise ValueError
            return int(float(value))
        if param.type == "float":
            return float(value)
        if param.type == "bool":
            if isinstance(value, bool):
                return value
            raise ValueError
        if param.type == "choice":
            if value not in (param.choices or ()):
                raise ValueError
            return value
        return str(value)
    except (TypeError, ValueError):
        raise ConfigError(
            f"value {value!r} is not valid for parameter '{param.name}' ({param.type}). "
            "Use values of that type."
        ) from None


_OPS: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def compile_constraint(text: str, names: Sequence[str]) -> Callable[[Combo], bool]:
    """A predicate over parameter names. Only names, numbers, strings, arithmetic, comparisons,
    ``and``/``or``/``not`` and parentheses are accepted: no calls, attributes or subscripts."""
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError as exc:
        raise ConfigError(f"constraint '{text}' is not a valid expression: {exc.msg}.") from exc

    def check(node: ast.AST) -> None:
        allowed = (
            ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd,
            ast.BinOp, ast.Compare, ast.Constant, ast.Name, ast.Load, *tuple(_OPS),
        )  # fmt: skip
        if not isinstance(node, allowed):
            raise ConfigError(
                f"constraint '{text}' uses {type(node).__name__}, which is not allowed. Use "
                "parameter names, numbers, + - * / // %, comparisons, and, or, not."
            )
        if isinstance(node, ast.Name) and node.id not in names:
            raise ConfigError(
                f"constraint '{text}' uses '{node.id}', which is not a parameter. "
                f"Parameters: {', '.join(names)}."
            )
        for child in ast.iter_child_nodes(node):
            check(child)

    check(tree)

    def run(node: ast.AST, p: Combo) -> Any:
        if isinstance(node, ast.Expression):
            return run(node.body, p)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return p[node.id]
        if isinstance(node, ast.UnaryOp):
            value = run(node.operand, p)
            return (
                (not value)
                if isinstance(node.op, ast.Not)
                else (-value if isinstance(node.op, ast.USub) else +value)
            )
        if isinstance(node, ast.BinOp):
            return _OPS[type(node.op)](run(node.left, p), run(node.right, p))
        if isinstance(node, ast.BoolOp):
            values = (run(v, p) for v in node.values)
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.Compare):
            left = run(node.left, p)
            for op, right_node in zip(node.ops, node.comparators, strict=True):
                right = run(right_node, p)
                if not _OPS[type(op)](left, right):
                    return False
                left = right
            return True
        raise ConfigError(f"constraint '{text}' cannot be evaluated.")

    def predicate(combo: Combo) -> bool:
        try:
            return bool(run(tree, combo))
        except ZeroDivisionError:
            return False

    return predicate


def expand_grid(
    spec: AlphaSpec,
    grid: Mapping[str, Any],
    constraint: str | None = None,
    max_combos: int = 5000,
) -> list[Combo]:
    """The combinations in the order of the alpha's signature (so step indexes are stable);
    parameters not in the grid keep their defaults. Raises when there are more than
    ``max_combos`` (the count is in the message)."""
    known = {p.name: p for p in spec.params}
    unknown = [n for n in grid if n not in known]
    if unknown:
        raise ConfigError(
            f"alpha '{spec.name}' has no parameter {', '.join(map(repr, unknown))}. "
            f"Its parameters are: {', '.join(known) or 'none'}."
        )
    names = [p.name for p in spec.params if p.name in grid]
    axes = []
    for name in names:
        values = [_convert(known[name], v) for v in parse_values(grid[name])]
        if not values:
            raise ConfigError(f"parameter '{name}' has no values. Give at least one.")
        axes.append(values)
    size = math.prod(len(a) for a in axes) if axes else 1
    if size > max_combos:
        raise ConfigError(
            f"the grid has {size} combinations, more than max_combos={max_combos}. Narrow the "
            "ranges or raise max_combos deliberately."
        )
    predicate = (
        compile_constraint(constraint, [p.name for p in spec.params]) if constraint else None
    )
    out: list[Combo] = []
    for chosen in itertools.product(*axes):
        combo = {**spec.defaults, **dict(zip(names, chosen, strict=True))}
        if predicate is None or predicate(combo):
            out.append({n: combo[n] for n in names} or {})
    if not out:
        raise ConfigError("the constraint removes every combination. Relax it or widen the grid.")
    return out


def preview(settings: Settings, request: dict[str, Any]) -> dict[str, Any]:
    """How many combinations a request would run (shown live while the grid is edited)."""
    spec = backtest_service.resolve_alpha(settings, request)
    try:
        combos = expand_grid(
            spec,
            request.get("grid") or {},
            request.get("constraint"),
            request.get("max_combos", 5000),
        )
        return {
            "alpha": spec.name,
            "combinations": len(combos),
            "problem": None,
            "sample": combos[:3],
        }
    except ConfigError as exc:
        return {"alpha": spec.name, "combinations": 0, "problem": str(exc), "sample": []}


# ---- statistics ------------------------------------------------------------------------------


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    """Spearman rank correlation, or ``None`` when it is undefined (fewer than 3 points or no
    variation)."""
    if len(x) < 3 or len(x) != len(y):
        return None
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    if vx == 0 or vy == 0:
        return None
    return cov / math.sqrt(vx * vy)


def overfit_indicators(
    steps: list[dict[str, Any]], combinations: int, in_sample_only: bool
) -> dict[str, Any]:
    """The overfitting indicators of Spec 12 section 3.1."""
    if in_sample_only:
        return {"combinations": combinations, "in_sample_only": True, "warning": None}
    eligible = [
        s for s in steps if s["eligible"] and s["train"] is not None and s["test"] is not None
    ]
    pairs = [(s["train"], s["test"]) for s in eligible]
    rho = spearman([p[0] for p in pairs], [p[1] for p in pairs])
    best = eligible[0] if eligible else None  # steps arrive ranked by training objective
    tests = sorted(p[1] for p in pairs)
    percentile = None
    if best is not None and tests:
        percentile = sum(1 for t in tests if t <= best["test"]) / len(tests)
    warning = None
    if best is not None and (
        (rho is not None and rho < 0.2)
        or (best["train"] > 0 and best["test"] < 0.5 * best["train"])
    ):
        warning = "Ranking does not hold out of sample; treat the best parameters as untrustworthy."
    return {
        "combinations": combinations,
        "in_sample_only": False,
        "rank_correlation": rho,
        "best_train": best["train"] if best else None,
        "best_test": best["test"] if best else None,
        "test_percentile_of_best": percentile,
        "warning": warning,
    }


# ---- runner ----------------------------------------------------------------------------------


def _iso(value: Any) -> str:
    return str(value.strftime("%Y-%m-%dT%H:%M:%SZ"))


def _reused(store: Store, config_hash: str) -> dict[str, Any] | None:
    """The result of a succeeded optimization with this hash, marked ``reused``."""
    found = store.find_by_config_hash(config_hash, "optimization")
    if found is None:
        return None
    run = store.get_run(found)
    steps = store.get_series(found, "steps") or []
    best = next((s for s in steps if s.get("eligible") and s.get("rank") is not None), None)
    return {
        "run_id": found,
        "summary": run["metrics"],
        "best_params": best["params"] if best else None,
        "duration_ms": run["duration_ms"],
        "reused": True,
    }


def run_optimization(
    settings: Settings,
    store: Store,
    request: dict[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    run_id: str | None = None,
    reuse: bool = False,
) -> dict[str, Any]:
    """Run a grid search and store it as a run of kind ``optimization``.

    With ``reuse`` a succeeded run with the same ``config_hash`` is returned with
    ``reused: True`` instead (Spec 12 section 5.2).
    """
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or new_run_id()
    began = time.monotonic()
    objective = request.get("objective") or "sharpe_ratio"
    if objective not in OBJECTIVES:
        raise ConfigError(
            f"objective '{objective}' is unknown. Use one of {', '.join(OBJECTIVES)}."
        )
    test_frac = float(request.get("test_frac", 0.3))
    no_split = bool(request.get("no_split", False))
    if not no_split and not 0.05 <= test_frac <= 0.7:
        raise ConfigError(f"test_frac must be between 0.05 and 0.7, got {test_frac}.")
    min_trades = int(request.get("min_trades", 0))
    spec = backtest_service.resolve_alpha(settings, request)
    combos = expand_grid(
        spec,
        request.get("grid") or {},
        request.get("constraint"),
        int(request.get("max_combos", 5000)),
    )
    dataset_id = backtest_service.dataset_for(settings, spec, request)
    profile_id = request.get("profile") or "binance_spot"
    info = data_service.dataset_info(settings, dataset_id)
    failure: Exception | None = None
    key: tuple[str, str] | None = None
    try:
        df, base_config = window_service.load_window(settings, dataset_id, request)
        profile = profile_service.get_profile(settings, profile_id)
        risk = _core.RiskConfig.from_dict(request.get("risk") or {})
        whole = _core.BacktestConfig.from_dict(base_config)
        inputs = backtest_service.run_inputs(
            "optimization", spec, request, dataset_id, info["fingerprint"], profile_id, profile,
            whole, risk,
        )  # fmt: skip
        split = {
            "no_split": no_split,
            "test_frac": test_frac,
            "test_start": request.get("test_start"),
        }
        key = backtest_service.config_key(
            {
                **inputs,
                "grid": request.get("grid") or {},
                "combinations": combos,
                "constraint": request.get("constraint"),
                "split": split,
                "objective": objective,
                "min_trades": min_trades,
            }
        )
    except Exception as exc:  # recorded as the run's failure below
        failure = exc
    if reuse and key is not None:
        found = _reused(store, key[0])
        if found is not None:
            report("done", 100.0, f"reused run {found['run_id']}")
            return found
    store.create_run(
        run_id, "optimization", request, alpha=spec.name, dataset=dataset_id,
        dataset_fingerprint=info["fingerprint"], profile=profile_id,
        config_hash=key[0] if key else None, config_json=key[1] if key else None,
        engine_version=backtest_service.engine_version(),
    )  # fmt: skip
    try:
        if failure is not None:
            raise failure
        start = whole.start
        times = sorted(t for t in set(df["datetime"].to_list()) if start is None or t >= start)
        split_at: int | None = None
        if not no_split:
            if request.get("test_start"):
                cut = request["test_start"].replace("+00:00", "Z")
                split_at = next((i for i, t in enumerate(times) if _iso(t) >= cut), None)
            else:
                split_at = int(len(times) * (1 - test_frac))
            if split_at is None or not 10 <= split_at <= len(times) - 10:
                raise ConfigError(
                    "the train/test split leaves fewer than 10 bars on one side. Change test_frac."
                )
        periods: dict[str, dict[str, Any]] = {}
        if split_at is None:
            periods["train"] = {**base_config}
        else:
            periods["train"] = {**base_config, "end": _iso(times[split_at - 1])}
            periods["test"] = {**base_config, "start": _iso(times[split_at])}
        configs = {
            k: _core.BacktestConfig.from_dict({**v, "check": False}) for k, v in periods.items()
        }

        steps: list[dict[str, Any]] = []
        for index, params in enumerate(combos):
            token.check()
            report("search", 100.0 * index / len(combos), f"{index + 1}/{len(combos)} {params}")
            weights = evaluate(spec, df, params)
            row: dict[str, Any] = {"index": index, "params": params}
            for name, config in configs.items():
                metrics = _core.simulate(
                    df,
                    weights,
                    profile,
                    config=config,
                    risk=risk,
                    cancel=token,
                    sectors=request.get("sectors") or None,
                ).metrics
                row[name] = metrics.get(objective)
                row[f"{name}_metrics"] = {
                    k: metrics.get(k)
                    for k in ("total_return", "sharpe_ratio", "max_drawdown", "trades")
                }
            trades = row["train_metrics"].get("trades") or 0
            row["trades"] = trades
            row["eligible"] = row["train"] is not None and trades >= min_trades
            row.setdefault("test", None)
            steps.append(row)
        ranked = sorted(
            steps,
            key=lambda s: (
                not s["eligible"],
                -(s["train"] if s["train"] is not None else -math.inf),
            ),
        )
        for rank, step in enumerate(ranked, 1):
            step["rank"] = rank if step["eligible"] else None
        summary = overfit_indicators(ranked, len(combos), no_split)
        summary.update(
            {
                "objective": objective,
                "split_time": _iso(times[split_at]) if split_at is not None else None,
            }
        )
        duration = int((time.monotonic() - began) * 1000)
        store.finish_run(
            run_id,
            "succeeded",
            duration,
            metrics=summary,
            diagnostics={"bars": len(times), "combinations": len(combos)},
            series={"steps": ranked},
        )
        report("done", 100.0, "")
        best = next((s for s in ranked if s["eligible"]), None)
        return {
            "run_id": run_id,
            "summary": summary,
            "best_params": best["params"] if best else None,
            "duration_ms": duration,
        }
    except BaseException as exc:
        cancelled = type(exc).__name__ == "CancelledError"
        store.finish_run(
            run_id, "cancelled" if cancelled else "failed", int((time.monotonic() - began) * 1000),
            error=None if cancelled else f"{type(exc).__name__}: {exc}",
        )  # fmt: skip
        raise
