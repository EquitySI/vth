"""Parameter optimization with a train/test split (Spec 12).

The alpha is evaluated once per parameter combination on the whole panel (so indicators are warm
at the split), the ledger runs on the training period and on the test period with fresh cash,
and combinations are ranked by their **training** objective only. Test metrics are reported,
never used to choose. ``rank_correlation`` and friends say how far the ranking holds out of
sample.
"""

from __future__ import annotations

import ast
import io
import itertools
import json
import math
import operator
import re
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import MINYEAR, UTC, datetime
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import CancelledError, ConfigError, LookaheadBiasError
from vector_trading.host import evaluate
from vector_trading.host.registry import AlphaSpec, ParamSpec
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import check_process, fold_check, parity
from vector_trading.services import data as data_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import profiles as profile_service
from vector_trading.services import window as window_service
from vector_trading.services.run_reuse import unsafe_run
from vector_trading.services.settings import Settings
from vector_trading.services.store import STEP_METRICS, STEP_TEST_METRICS, Store, new_run_id

Progress = Callable[[str, float, str], None]
Combo = dict[str, Any]

#: Every metric of Spec 10 section 5 can be the objective (Spec 12 section 4).
OBJECTIVES = tuple(name for name, _ in _core.metrics_catalog())
#: The objectives the metric catalog ranks smallest first; every other one ranks largest first.
LOWER_IS_BETTER = frozenset(_core.metrics_lower_is_better())

#: The form of what an optimization stores: full metric sets, every non-error step ranked, an
#: ``error`` per step, top-k artifacts and the pre-check; from 3 the sweep reads its own panel and
#: each combination gets its own copy of it; from 4 each objective ranks in its own direction. It
#: is part of ``config_hash``, so a run stored in an older form is never reused as one of this form.
RUNNER = 4

#: Name prefix of the threads of a parallel sweep.
SWEEP_THREAD = "vt-sweep"

IN_SAMPLE_ONLY = "in-sample only"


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
    allow: Callable[[Combo], Any] | None = None,
) -> list[Combo]:
    """The combinations in the order of the alpha's signature (so step indexes are stable);
    parameters not in the grid keep their defaults. Raises when there are more than
    ``max_combos`` (the count is in the message).

    ``allow`` is the callable constraint of the Python API (Spec 12 section 2.2): it gets each
    combination that passed the text ``constraint``, with every parameter, and a false answer
    drops it."""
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
        if (predicate is None or predicate(combo)) and (allow is None or allow(dict(combo))):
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
    steps: list[dict[str, Any]], combinations: int, in_sample_only: bool, objective: str
) -> dict[str, Any]:
    """The overfitting indicators of Spec 12 section 3.1, each in the direction of ``objective``:
    smaller is better for :data:`LOWER_IS_BETTER`, larger for every other metric."""
    if in_sample_only:
        return {"combinations": combinations, "in_sample_only": True, "warning": None}
    eligible = [
        s for s in steps if s["eligible"] and s["train"] is not None and s["test"] is not None
    ]
    pairs = [(s["train"], s["test"]) for s in eligible]
    rho = spearman([p[0] for p in pairs], [p[1] for p in pairs])
    best = eligible[0] if eligible else None  # steps arrive ranked by training objective
    tests = sorted(p[1] for p in pairs)
    lower = objective in LOWER_IS_BETTER
    percentile = None
    if best is not None and tests:
        beaten = [t for t in tests if (t >= best["test"] if lower else t <= best["test"])]
        percentile = len(beaten) / len(tests)
    warning = None
    if best is not None:
        train, test = best["train"], best["test"]
        decays = test > 2 * train if lower else test < 0.5 * train
        if (rho is not None and rho < 0.2) or (train > 0 and decays):
            warning = (
                "Ranking does not hold out of sample; treat the best parameters as untrustworthy."
            )
    return {
        "combinations": combinations,
        "in_sample_only": False,
        "rank_correlation": rho,
        "best_train": best["train"] if best else None,
        "best_test": best["test"] if best else None,
        "test_percentile_of_best": percentile,
        "warning": warning,
    }


# ---- ranking ---------------------------------------------------------------------------------


def _rank_key(step: Mapping[str, Any], objective: str) -> tuple[bool, bool, bool, float, int]:
    train = step["train"]
    sign = 1.0 if objective in LOWER_IS_BETTER else -1.0
    return (
        step.get("error") is not None,
        not step["eligible"],
        train is None,
        sign * train if train is not None else 0.0,
        step["index"],
    )


def rank_steps(steps: list[dict[str, Any]], objective: str) -> list[dict[str, Any]]:
    """The steps in rank order (Spec 12 section 4): eligible steps by training ``objective``,
    best first in the metric's own direction (smallest first for :data:`LOWER_IS_BETTER`, largest
    first for every other metric), then the ineligible ones the same way (a ``null`` objective
    last), ties broken by step index. Every step gets ``rank`` 1, 2, ... except a step with an
    ``error``: it comes last with ``rank = None``."""
    ranked = sorted(steps, key=lambda step: _rank_key(step, objective))
    position = 0
    for step in ranked:
        if step.get("error") is None:
            position += 1
            step["rank"] = position
        else:
            step["rank"] = None
    return ranked


# ---- runner ----------------------------------------------------------------------------------


def _iso(value: Any) -> str:
    return str(value.strftime("%Y-%m-%dT%H:%M:%SZ"))


#: The ``test_start`` forms Spec 12 reads: a date, or a date and a time after ``T`` or a space,
#: then optionally ``Z``, ``UTC`` or a ``+HH:MM`` offset. A value without one is UTC, the zone of
#: every bar time; any other zone name is refused, never guessed.
_TEST_START = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})"
    r"(?:[T ](?P<time>\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?))?"
    r"\s*(?P<zone>[Zz]|UTC|utc|[+-]\d{2}:?\d{2})?"
)

#: The ``test_start`` forms whose split never moved: the text comparison used before every form
#: was read as an instant already split them at the instant they name.
_SPLIT_UNMOVED = re.compile(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|\+00:00)?")


def split_instant(text: str) -> datetime:
    """The UTC instant a ``test_start`` names. A value without ``Z``, ``UTC`` or an offset is UTC.
    An instant before year 1 or after year 9999 in UTC is the first or the last ``datetime``, so
    it splits before or after every bar. Raises :class:`ConfigError` for any other spelling."""
    found = _TEST_START.fullmatch(text.strip())
    parsed: datetime | None = None
    if found is not None:
        zone = found["zone"] or "+00:00"
        if zone.upper() in ("Z", "UTC"):
            zone = "+00:00"
        try:
            parsed = datetime.fromisoformat(f"{found['date']}T{found['time'] or '00:00'}{zone}")
        except ValueError:
            parsed = None
    if parsed is None:
        raise ConfigError(
            f"test_start '{text}' is not a time this run can read. Write YYYY-MM-DD or "
            "YYYY-MM-DDTHH:MM:SS, optionally followed by Z, UTC or an offset such as +07:00; "
            "a value without one is UTC."
        )
    try:
        return parsed.astimezone(UTC)
    except OverflowError:
        if parsed.year == MINYEAR:
            return datetime.min.replace(tzinfo=UTC)
        return datetime.max.replace(tzinfo=UTC)


def _split_key(no_split: bool, test_frac: float, test_start: str | None) -> dict[str, Any]:
    """The split part of ``config_hash``. A ``test_start`` whose split moved since every form is
    read as an instant also gets that instant, so a run stored with the old split is not reused."""
    split: dict[str, Any] = {"no_split": no_split, "test_frac": test_frac, "test_start": test_start}
    if test_start and not no_split and not _SPLIT_UNMOVED.fullmatch(test_start):
        split["test_start_utc"] = _iso(split_instant(test_start))
    return split


def _parquet(columns: dict[str, list[Any]]) -> bytes:
    buffer = io.BytesIO()
    pl.DataFrame(columns).write_parquet(buffer, compression="zstd")
    return buffer.getvalue()


def _reused(store: Store, config_hash: str) -> dict[str, Any] | None:
    """The result of a succeeded optimization with this hash, marked ``reused``."""
    found = store.find_by_config_hash(config_hash, "optimization")
    if found is None:
        return None
    try:
        run = store.get_run(found)
        steps = store.get_series(found, "steps") or []
    except Exception:  # an unreadable run is never reused
        return None
    if backtest_service.never_reuse(run):
        return None
    best = next((s for s in steps if s.get("eligible") and s.get("rank") == 1), None)
    out = {
        "run_id": found,
        "alpha": run["alpha"],
        "summary": run["metrics"],
        "best_params": best["params"] if best else None,
        "duration_ms": run["duration_ms"],
        "reused": True,
    }
    warnings = (run.get("diagnostics") or {}).get("warnings")
    if warnings:
        out["warnings"] = warnings
    return out


def _count(request: Mapping[str, Any], key: str, default: int) -> int:
    value = request.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigError(f"{key} must be a whole number >= 0, got {value!r}.")
    return value


def _jobs(jobs: Any) -> int:
    if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
        raise ConfigError(f"jobs must be a whole number >= 1, got {jobs!r}.")
    return jobs


def effective_jobs(settings: Settings, jobs: int) -> int:
    """The threads a sweep runs on: ``jobs`` capped at ``settings.max_jobs`` (at least 1)."""
    return min(jobs, max(1, settings.max_jobs))


#: What one combination gives: its step record, its results by period and the seconds it took.
Step = tuple[dict[str, Any], dict[str, Any], float]


def _sweep(
    combos: Sequence[Combo],
    threads: int,
    hand_out: Callable[[int, Combo], None],
    run: Callable[[int, Combo], Step],
    keep: Callable[[dict[str, Any], dict[str, Any], float], None],
) -> None:
    """Run every combination: ``hand_out`` in the calling thread before a combination is handed
    out, ``run`` on one of ``threads`` threads (in the calling thread when 1), ``keep`` in the
    calling thread with each result as it finishes. At most ``threads`` combinations are handed
    out and not yet kept. Anything ``run`` raises ends the sweep: nothing more is handed out,
    the running combinations finish, no thread is left, and the error is raised here."""
    if threads == 1:
        for index, params in enumerate(combos):
            hand_out(index, params)
            keep(*run(index, params))
        return
    pending: dict[Future[Step], int] = {}
    todo = iter(enumerate(combos))
    pool = ThreadPoolExecutor(max_workers=threads, thread_name_prefix=SWEEP_THREAD)
    try:
        while True:
            while len(pending) < threads and (item := next(todo, None)) is not None:
                hand_out(*item)
                pending[pool.submit(run, *item)] = item[0]
            if not pending:
                return
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in sorted(done, key=pending.__getitem__):
                del pending[future]
                keep(*future.result())
    finally:
        for future in pending:
            future.cancel()
        pool.shutdown(wait=True)


def _finite(value: Any) -> Any:
    """``value`` with NaN and infinity as ``None``, in lists and dicts too (Spec 03 section 10)."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


def _metrics_json(metrics: dict[str, Any]) -> str:
    return json.dumps(_finite(metrics), sort_keys=True, separators=(",", ":"), allow_nan=False)


def step_row(
    step: dict[str, Any], params_hash: str, params_json: str, seconds: float
) -> dict[str, Any]:
    """The ``run_steps`` row of one ranked step record (Spec 12 section 5.3).

    A step with an ``error`` has no metrics: its metric columns are ``NULL`` and its
    ``metrics_json`` is ``{}``. The test columns are ``NULL`` when the step has no test metrics
    (no split, or an error).
    """
    train = step.get("train_metrics") or {}
    test = step.get("test_metrics")
    return {
        "idx": step["index"],
        "params_hash": params_hash,
        "params_json": params_json,
        "error": step.get("error"),
        "eligible": int(bool(step.get("eligible"))),
        "rank": step.get("rank"),
        "seconds": seconds,
        **{m: _finite(train.get(m)) for m in STEP_METRICS},
        "metrics_json": _metrics_json(train),
        **{f"test_{m}": _finite((test or {}).get(m)) for m in STEP_TEST_METRICS},
        "test_metrics_json": _metrics_json(test) if test is not None else None,
    }


def _step_rows(steps: list[dict[str, Any]], seconds: dict[int, float]) -> list[dict[str, Any]]:
    """The ``run_steps`` rows of ranked steps: one per parameter set, from the step with its
    lowest index. ``run_steps`` keys a parameter set by ``params_hash`` and a grid may repeat
    one, so a repeat is left out there and kept in the ``steps`` series; the row keeps its own
    ``idx`` and ``rank``."""
    rows: dict[str, dict[str, Any]] = {}
    for step in sorted(steps, key=lambda s: s["index"]):
        tag = backtest_service.params_hash(step["params"])
        if tag not in rows:
            text = backtest_service.canonical_json(step["params"])
            rows[tag] = step_row(step, tag, text, seconds[step["index"]])
    return list(rows.values())


def sweep_window(
    settings: Settings, dataset_id: str, request: dict[str, Any], profile: Any = None
) -> tuple[Any, dict[str, Any]]:
    """The panel and config of :func:`window_service.load_window`, but read for this sweep alone
    and not taken from the panel cache: the pre-check, a backtest or another sweep evaluate
    alphas on the cached panel, and a column an alpha writes there stays on it. The panel is on
    the trading day of ``profile``."""
    window = request.get("range") or {}
    frame = data_service.read_frame(
        settings, dataset_id, window.get("symbols"), None, window.get("to")
    )
    panel = data_service.to_panel(frame, request.get("interval"), profile)
    return panel, window_service.trading_config(request)


# ---- walk-forward ----------------------------------------------------------------------------

WALK_FORWARD_MODES = ("rolling", "expanding")
WALK_FORWARD_KEYS = ("mode", "window_bars", "step_bars", "embargo_bars")

#: Fewest bars of a training window and of a test fold, as for each side of a train/test split.
MIN_FOLD_BARS = 10

WALK_FORWARD_LABEL = "walk-forward"


def walk_forward_options(request: Mapping[str, Any]) -> dict[str, Any] | None:
    """The checked ``walk_forward`` options of a request, or ``None`` when it has none (a run
    with a single train/test split, whose result and ``config_hash`` stay as they were)."""
    raw = request.get("walk_forward")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ConfigError(
            "walk_forward must be a mapping of mode, window_bars, step_bars and embargo_bars."
        )
    unknown = sorted(str(k) for k in raw if k not in WALK_FORWARD_KEYS)
    if unknown:
        raise ConfigError(
            f"walk_forward has unknown keys {', '.join(unknown)}. "
            f"Use only {', '.join(WALK_FORWARD_KEYS)}."
        )
    mode = raw.get("mode") or "rolling"
    if mode not in WALK_FORWARD_MODES:
        raise ConfigError(
            f"walk_forward mode '{mode}' is unknown. Use {' or '.join(WALK_FORWARD_MODES)}."
        )
    options: dict[str, Any] = {"mode": mode}
    for key, least in (("window_bars", MIN_FOLD_BARS), ("step_bars", MIN_FOLD_BARS)):
        if raw.get(key) is None:
            raise ConfigError(f"walk_forward needs {key}, a whole number >= {least}.")
        options[key] = _count(raw, key, least)
        if options[key] < least:
            raise ConfigError(f"walk_forward {key} must be >= {least}, got {options[key]}.")
    options["embargo_bars"] = _count(raw, "embargo_bars", 0)
    if request.get("no_split"):
        raise ConfigError("walk_forward and no_split cannot be used together. Pick one.")
    if request.get("test_start"):
        raise ConfigError(
            "walk_forward and test_start cannot be used together: the folds set the test periods."
        )
    return options


def walk_forward_folds(
    bars: int, mode: str, window_bars: int, step_bars: int, embargo_bars: int
) -> list[dict[str, int]]:
    """The folds over ``bars`` bar positions, in time order. Fold ``k`` trains on
    ``[train_start, train_end)`` (the last ``window_bars`` bars when rolling, every bar from the
    first when expanding), skips ``embargo_bars`` bars and tests on the next ``step_bars`` bars
    ``[test_start, test_end)``; the next fold moves ``step_bars`` on, so the test periods follow
    each other without a gap or an overlap. Only whole folds are made: the last bars that do not
    fill a test period are not used. Raises :class:`ConfigError` when not one fold fits."""
    need = window_bars + embargo_bars + step_bars
    if bars < need:
        raise ConfigError(
            f"walk-forward needs at least window_bars + embargo_bars + step_bars = {need} bars, "
            f"the range has {bars}. Lower them or widen the range."
        )
    folds = []
    train_end = window_bars
    while train_end + embargo_bars + step_bars <= bars:
        test_start = train_end + embargo_bars
        folds.append(
            {
                "train_start": 0 if mode == "expanding" else train_end - window_bars,
                "train_end": train_end,
                "test_start": test_start,
                "test_end": test_start + step_bars,
            }
        )
        train_end += step_bars
    return folds


def fold_stability(
    chosen: Sequence[Combo | None],
    objectives: Sequence[Sequence[float | None]],
    names: Sequence[str],
) -> dict[str, Any]:
    """How far the choice holds from one fold to the next, from each fold's chosen parameters
    (``None`` when it chose none) and the training objective of every combination in each fold
    (``None`` when not eligible). ``stability_score`` is the share of consecutive folds that chose
    the same parameters, ``param_changes`` counts how often each parameter's chosen value
    changed, and ``rank_stability`` is the mean Spearman correlation of the objectives between
    consecutive folds. A score is ``None`` when it is undefined (fewer than two consecutive folds
    with a choice, or no correlation)."""
    both = [(a, b) for a, b in itertools.pairwise(chosen) if a is not None and b is not None]
    score = sum(1 for a, b in both if a == b) / len(both) if both else None
    changes = {n: sum(1 for a, b in both if a.get(n) != b.get(n)) for n in names}
    rhos = []
    for x, y in itertools.pairwise(objectives):
        common = [(a, b) for a, b in zip(x, y, strict=True) if a is not None and b is not None]
        rho = spearman([a for a, _ in common], [b for _, b in common])
        if rho is not None:
            rhos.append(rho)
    return {
        "stability_score": score,
        "param_changes": changes,
        "rank_stability": sum(rhos) / len(rhos) if rhos else None,
    }


def _concat(tables: Sequence[Mapping[str, list[Any]]]) -> dict[str, list[Any]]:
    columns: dict[str, list[Any]] = {}
    for table in tables:
        for name, values in table.items():
            columns.setdefault(name, []).extend(values)
    return columns


def stitch_equity(tables: Sequence[Mapping[str, list[Any]]]) -> dict[str, list[Any]]:
    """The test equity tables of the folds one after the other, with ``drawdown`` taken again
    over the whole stitched curve (``equity / running peak - 1``). The folds run on chained cash,
    so the curve has no jump between them."""
    columns = _concat(tables)
    if "equity" in columns and "drawdown" in columns:
        peak = -math.inf
        drawdown: list[float | None] = []
        for value in columns["equity"]:
            if value is None or not math.isfinite(value):
                drawdown.append(None)
                continue
            peak = max(peak, value)
            drawdown.append(value / peak - 1.0 if peak > 0 else 0.0)
        columns["drawdown"] = drawdown
    return columns


def _precheck(
    settings: Settings,
    request: dict[str, Any],
    config: _core.BacktestConfig,
    index: int,
    params: Combo,
    done: list[dict[str, Any]],
    cancel: Any = None,
) -> None:
    """The prefix pre-check of one combination; records it in ``done`` when it ran."""
    if not config.check:
        return
    bars = check_service.precheck(settings, {**request, "params": params}, config, cancel=cancel)
    done.append({"index": index, "params": params, "bars": bars})


class _Parity:
    """With the check on, every in-process evaluation whose weights are simulated is compared
    with a fresh-process evaluation of the same frame (``parity.same_as_fresh``) before anything
    uses them; a difference or a failed fresh process ends the run."""

    def __init__(self, enabled: bool, spec: AlphaSpec, token: Any) -> None:
        self.enabled = enabled
        self.spec = spec
        self.token = token
        self.request = check_process.build_request(spec) if enabled else None

    def pristine(self, frame: Any) -> Any:
        """A copy of ``frame`` taken before the alpha sees it (it may add columns)."""
        return frame.slice_time() if self.enabled else None

    def verify(self, pristine: Any, weights: Any, params: Combo) -> None:
        if not self.enabled:
            return
        fresh, dtype = parity.fresh_weights(
            self.spec, pristine, dict(params), self.token, self.request
        )
        parity.same_as_fresh(pristine, weights, fresh, dtype)


def _mean(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None and math.isfinite(v)]
    return sum(known) / len(known) if known else None


#: Runs the ledger: ``(panel, weights, config dict) -> BacktestResult``.
Simulate = Callable[[Any, Any, dict[str, Any]], Any]


def _walk_forward(
    folds: list[dict[str, int]],
    times: Sequence[Any],
    df: Any,
    spec: AlphaSpec,
    combos: Sequence[Combo],
    base_config: dict[str, Any],
    initial_cash: float,
    simulate: Simulate,
    objective: str,
    min_trades: int,
    threads: int,
    token: Any,
    report: Progress,
    parity: _Parity | None = None,
    check: Callable[[dict[str, Any], Any], None] | None = None,
) -> dict[str, Any]:
    """Walk-forward over ``folds`` (Spec 12 section 3.2).

    Each fold ranks every combination on its training window with a panel cut at the window's
    last bar, so no bar after it (the embargo, the test period, later folds) reaches the alpha,
    the ledger or the choice. Its first eligible step is its choice. Then each choice is tested
    on its fold's test period with a panel cut at the period's last bar, the folds in time order
    on chained cash: a fold starts with the equity the fold before it ended with. A fold with no
    eligible step, or whose choice raises on the test period, holds no position there. ``check``
    pre-checks each choice on a copy of its test period's panel before the test."""
    parity = parity or _Parity(False, spec, token)
    total = len(combos) * len(folds)
    seconds = dict.fromkeys(range(len(combos)), 0.0)
    records: list[dict[str, Any]] = []
    objectives: list[list[float | None]] = []
    last: list[dict[str, Any]] = []
    for number, fold in enumerate(folds, 1):
        first, cut = times[fold["train_start"]], times[fold["train_end"] - 1]
        panel = df.slice_time(None, cut)
        config = {**base_config, "start": _iso(first), "end": _iso(cut)}
        rows: list[dict[str, Any]] = []

        def hand_out(index: int, params: Combo, number: int = number) -> None:
            token.check()
            done = (number - 1) * len(combos) + index
            report(
                "search",
                100.0 * done / total,
                f"fold {number}/{len(folds)} {index + 1}/{len(combos)} {params}",
            )

        def run(index: int, params: Combo, panel: Any = panel, config: Any = config) -> Step:
            token.check()
            started = time.monotonic()
            row: dict[str, Any] = {
                "index": index, "params": params, "error": None, "train": None, "test": None,
                "train_metrics": None, "test_metrics": None, "trades": None, "eligible": False,
            }  # fmt: skip
            frame = panel.slice_time()  # its own DataFrame: df['x'] = ... stays in it
            pristine = parity.pristine(frame)
            try:
                weights = evaluate(spec, frame, params)
            except CancelledError:
                raise
            except Exception as exc:  # stored in the step; the sweep goes on
                row["error"] = f"{type(exc).__name__}: {exc}"
                return row, {}, time.monotonic() - started
            parity.verify(pristine, weights, params)  # a difference ends the run
            try:
                result = simulate(frame, weights, config)
            except CancelledError:
                raise
            except Exception as exc:  # stored in the step; the sweep goes on
                row["error"] = f"{type(exc).__name__}: {exc}"
            else:
                metrics = dict(result.metrics)
                trades = metrics.get("trades") or 0
                row.update(train=metrics.get(objective), train_metrics=metrics, trades=trades)
                row["eligible"] = row["train"] is not None and trades >= min_trades
            return row, {}, time.monotonic() - started

        def keep(
            row: dict[str, Any], _results: dict[str, Any], took: float, rows: list[Any] = rows
        ) -> None:
            rows.append(row)
            seconds[row["index"]] += took

        _sweep(combos, threads, hand_out, run, keep)
        rows.sort(key=lambda row: row["index"])
        objectives.append([r["train"] if r["eligible"] else None for r in rows])
        last = rank_steps(rows, objective)
        chosen = next((r for r in last if r["eligible"]), None)
        records.append(
            {
                "fold": number,
                "train_start": _iso(first),
                "train_end": _iso(cut),
                "train_bars": fold["train_end"] - fold["train_start"],
                "test_start": _iso(times[fold["test_start"]]),
                "test_end": _iso(times[fold["test_end"] - 1]),
                "test_bars": fold["test_end"] - fold["test_start"],
                "index": chosen["index"] if chosen else None,
                "params": chosen["params"] if chosen else None,
                "train": chosen["train"] if chosen else None,
                "test": None,
                "test_metrics": None,
                "eligible": sum(1 for r in rows if r["eligible"]),
                "errors": sum(1 for r in rows if r["error"] is not None),
                "error": None,
                "start_equity": None,
                "end_equity": None,
            }
        )

    cash = initial_cash
    equity: list[dict[str, list[Any]]] = []
    trades: list[dict[str, list[Any]]] = []
    for record, fold in zip(records, folds, strict=True):
        token.check()
        report("test", 100.0, f"fold {record['fold']}/{len(folds)} out of sample")
        if cash <= 0:
            record["error"] = "no equity is left to test this fold"
            continue
        panel = df.slice_time(None, times[fold["test_end"] - 1])
        weights = None
        if record["params"] is not None:
            if check is not None:
                check(record, panel.slice_time())
            pristine = parity.pristine(panel)
            try:
                weights = evaluate(spec, panel, record["params"])
            except CancelledError:
                raise
            except Exception as exc:  # the fold holds no position; the error is stored
                record["error"] = f"{type(exc).__name__}: {exc}"
            if weights is not None:
                parity.verify(pristine, weights, record["params"])  # a difference ends the run
        held = weights is not None
        if weights is None:
            weights = panel["close"] * 0.0
        config = {
            **base_config,
            "start": record["test_start"],
            "end": record["test_end"],
            "initial_cash": cash,
        }
        result = simulate(panel, weights, config)
        metrics = _finite(dict(result.metrics))
        record["test_metrics"] = metrics
        record["test"] = metrics.get(objective) if held else None
        curve = backtest_service.iso_table(result.equity) or {}
        record["start_equity"] = cash
        if curve.get("equity"):
            cash = curve["equity"][-1]
        record["end_equity"] = cash
        equity.append(curve)
        trades.append(backtest_service.iso_table(result.trades) or {})

    stitched = stitch_equity(equity)
    values = [v for v in stitched.get("equity", []) if v is not None]
    drawdowns = [v for v in stitched.get("drawdown", []) if v is not None]
    tested = [r["test"] for r in records]
    names = list(combos[0]) if combos else []
    stability = fold_stability([r["params"] for r in records], objectives, names)
    return {
        "steps": last,
        "seconds": seconds,
        "equity": stitched,
        "trades": _concat(trades),
        "best_params": records[-1]["params"],
        "best_train": _mean([r["train"] for r in records]),
        "best_test": _mean(tested),
        "split_time": records[0]["test_start"],
        "walk_forward": {
            "folds": records,
            "evaluations": total,
            "oos_start": records[0]["test_start"],
            "oos_end": records[-1]["test_end"],
            "oos_bars": sum(r["test_bars"] for r in records),
            "unused_bars": len(times) - folds[-1]["test_end"],
            "oos_total_return": values[-1] / initial_cash - 1.0 if values else None,
            "oos_max_drawdown": min(drawdowns) if drawdowns else None,
            "mean_test": _mean(tested),
            "positive_test_folds": sum(1 for t in tested if t is not None and t > 0),
            **stability,
        },
    }


def _reuse_note(request: Any, inputs: Any, run_id: str, diagnostics: dict[str, Any]) -> str | None:
    """Mark ``diagnostics`` never to be reused when the custom operators changed during the run
    or it was started with ``unsafe_imports`` (written by the same ``finish_run`` that ends it)
    and say why the run is not reusable."""
    operators = (inputs or {}).get("operators")
    changed = backtest_service.operators_changed(operators, run_id) or unsafe_run(request)
    if changed:
        diagnostics["reuse"] = f"never: {changed}"
    return changed or backtest_service.operators_problem(inputs)


def _finish_walk_forward(
    settings: Settings,
    store: Store,
    request: dict[str, Any],
    run_id: str,
    spec: AlphaSpec,
    walk: dict[str, Any],
    walked: dict[str, Any],
    prechecks: list[dict[str, Any]],
    whole: _core.BacktestConfig,
    combos: Sequence[Combo],
    objective: str,
    min_trades: int,
    bars: int,
    warnings: list[str],
    began: float,
    token: Any,
    report: Progress,
    inputs: Any = None,
) -> dict[str, Any]:
    """Store a walk-forward run: its summary with the folds, the steps of the last fold's
    ranking, and the stitched out-of-sample ``equity`` and ``trades`` series. No step artifacts
    are stored. Each fold's choice was pre-checked before its test (:mod:`fold_check`)."""
    steps: list[dict[str, Any]] = walked["steps"]
    best_train, best_test = walked["best_train"], walked["best_test"]
    warning = None
    if (
        best_train is not None
        and best_test is not None
        and (best_train > 0 and best_test < 0.5 * best_train)
    ):
        warning = "Ranking does not hold out of sample; treat the best parameters as untrustworthy."
    summary: dict[str, Any] = {
        "combinations": len(combos),
        "in_sample_only": False,
        "rank_correlation": None,
        "best_train": best_train,
        "best_test": best_test,
        "test_percentile_of_best": None,
        "warning": warning,
        "objective": objective,
        "label": None,
        "split_time": walked["split_time"],
        "min_trades": min_trades,
        "eligible": sum(1 for s in steps if s["eligible"]),
        "errors": sum(1 for s in steps if s["error"] is not None),
        "top_k_artifacts": 0,
        "walk_forward": {**walk, **walked["walk_forward"]},
    }
    summary = _finite(summary)
    duration = int((time.monotonic() - began) * 1000)
    diagnostics: dict[str, Any] = {
        "bars": bars,
        "combinations": len(combos),
        "folds": len(walked["walk_forward"]["folds"]),
        "prechecks": prechecks,
    }
    if warnings:
        diagnostics["warnings"] = warnings
    note = _reuse_note(request, inputs, run_id, diagnostics)
    store.finish_run(
        run_id,
        "succeeded",
        duration,
        metrics=summary,
        diagnostics=diagnostics,
        series={"steps": steps, "equity": walked["equity"], "trades": walked["trades"]},
        steps=_step_rows(steps, walked["seconds"]),
    )
    report("done", 100.0, "")
    out: dict[str, Any] = {
        "run_id": run_id,
        "alpha": spec.name,
        "summary": summary,
        "best_params": walked["best_params"],
        "duration_ms": duration,
    }
    if warnings:
        out["warnings"] = warnings
    if note:
        out["not_reused"] = note
    return out


def run_optimization(
    settings: Settings,
    store: Store,
    request: dict[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    run_id: str | None = None,
    reuse: bool = False,
    jobs: int = 1,
    allow: Callable[[Combo], Any] | None = None,
) -> dict[str, Any]:
    """Run a grid search and store it as a run of kind ``optimization`` (Spec 12 section 4).

    Each step keeps the full metric set of both periods. A combination that raises is stored
    with its ``error`` and the sweep goes on. The prefix pre-check runs on the first combination
    before the sweep and on the best-ranked one after it (once when they are the same); a
    failed pre-check raises :class:`LookaheadBiasError` and the run is stored as failed. A
    walk-forward run pre-checks each fold's choice on its test period instead of the best-ranked
    one (:mod:`fold_check`). Equity and trades of the top ``top_k_artifacts`` steps are stored as
    artifacts. Each step is written as a ``run_steps`` row as it ends (:meth:`Store.add_step`), so
    the trials can be read while the run runs; the run's end update stores every step in the
    ``steps`` series that the readers read and writes the ranked rows again, one per parameter set
    with the seconds it took (Spec 12 section 5.3, :func:`_step_rows`). A walk-forward run writes
    its rows at the end only.

    With ``reuse`` a succeeded run with the same ``config_hash`` is returned with
    ``reused: True`` instead (Spec 12 section 5.2).

    ``jobs`` (capped at ``settings.max_jobs``) combinations run at once, on threads of this
    process (D-44); what is stored does not depend on it. Each combination gets its own shallow
    copy of the sweep's own panel (:func:`sweep_window`), which no evaluation outside the sweep
    can have written to. ``progress`` is called from the calling thread only.

    ``allow`` is the callable constraint of the Python API (:func:`expand_grid`); the request
    holds only the text one. The combinations it keeps go into ``config_hash``.
    """
    threads = effective_jobs(settings, _jobs(jobs))
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or new_run_id()
    began = time.monotonic()
    instruments_service.require_columns(request)
    objective = request.get("objective") or "sharpe_ratio"
    if objective not in OBJECTIVES:
        raise ConfigError(
            f"objective '{objective}' is unknown. Use one of {', '.join(OBJECTIVES)}."
        )
    test_frac = float(request.get("test_frac", 0.3))
    no_split = bool(request.get("no_split", False))
    if not no_split and not 0.05 <= test_frac <= 0.7:
        raise ConfigError(f"test_frac must be between 0.05 and 0.7, got {test_frac}.")
    test_start = request.get("test_start")
    if test_start and not no_split:
        split_instant(test_start)
    min_trades = _count(request, "min_trades", 10)
    top_k = _count(request, "top_k_artifacts", 5)
    walk = walk_forward_options(request)
    max_combos = int(request.get("max_combos", 5000))
    spec = backtest_service.resolve_alpha(settings, request)
    combos = expand_grid(
        spec,
        request.get("grid") or {},
        request.get("constraint"),
        max_combos,
        allow,
    )
    dataset_id = backtest_service.dataset_for(settings, spec, request)
    profile_id = request.get("profile") or "binance_spot"
    info = data_service.dataset_info(settings, dataset_id)
    failure: Exception | None = None
    key: tuple[str, str] | None = None
    inputs: dict[str, Any] | None = None
    try:
        profile = profile_service.get_profile(settings, profile_id)
        df, base_config = sweep_window(settings, dataset_id, request, profile)
        risk = _core.RiskConfig.from_dict(request.get("risk") or {})
        whole = _core.BacktestConfig.from_dict(base_config)
        inputs = backtest_service.run_inputs(
            "optimization", spec, request, dataset_id, info["fingerprint"], profile_id, profile,
            whole, risk, run_id,
        )  # fmt: skip
        split = _split_key(no_split, test_frac, test_start)
        fields = {
            **inputs,
            "grid": request.get("grid") or {},
            "combinations": combos,
            "constraint": request.get("constraint"),
            "split": split,
            "objective": objective,
            "min_trades": min_trades,
            "top_k_artifacts": top_k,
            "runner": RUNNER,
        }
        if walk is not None:  # a run without it keeps the hash it always had
            fields["walk_forward"] = walk
        key = backtest_service.config_key(fields)
    except Exception as exc:  # recorded as the run's failure below
        failure = exc
    if reuse and key is not None and unsafe_run(request) is None:
        found = _reused(store, key[0])
        if found is not None:
            report("done", 100.0, f"reused run {found['run_id']}")
            return found
    store.create_run(
        run_id, "optimization", request, alpha=spec.name, dataset=dataset_id,
        dataset_fingerprint=info["fingerprint"], profile=profile_id,
        config_hash=key[0] if key else None, config_json=key[1] if key else None,
        engine_version=backtest_service.engine_version(),
        diagnostics={"combinations": len(combos)},
    )  # fmt: skip
    try:
        if failure is not None:
            raise failure
        warnings = instruments_service.sector_warnings(request, df["symbol"].to_list())
        sizes = instruments_service.size_rules(request)
        sectors = instruments_service.sectors_of(request)
        start = whole.start
        times = sorted(t for t in set(df["datetime"].to_list()) if start is None or t >= start)
        split_at: int | None = None
        folds: list[dict[str, int]] = []
        if walk is not None:
            folds = walk_forward_folds(
                len(times),
                walk["mode"],
                walk["window_bars"],
                walk["step_bars"],
                walk["embargo_bars"],
            )
            if len(combos) * len(folds) > max_combos:
                raise ConfigError(
                    f"walk-forward runs {len(combos)} combinations on {len(folds)} folds, "
                    f"{len(combos) * len(folds)} evaluations, more than max_combos={max_combos}. "
                    "Narrow the grid, raise step_bars or raise max_combos deliberately."
                )
        elif not no_split:
            if test_start:
                instant = split_instant(test_start)
                split_at = next((i for i, t in enumerate(times) if t >= instant), None)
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

        parity = _Parity(whole.check, spec, token)
        prechecks: list[dict[str, Any]] = []
        first_error: str | None = None
        report("check", 0.0, "look-ahead pre-check")
        try:
            _precheck(settings, request, whole, 0, combos[0], prechecks, token)
        except (LookaheadBiasError, CancelledError):
            raise
        except Exception as exc:  # the first combination's own error, stored in its step
            first_error = f"{type(exc).__name__}: {exc}"

        if walk is not None:

            def simulate(frame: Any, weights: Any, config: dict[str, Any]) -> Any:
                return _core.simulate(
                    frame,
                    weights,
                    profile,
                    config=_core.BacktestConfig.from_dict({**config, "check": False}),
                    risk=risk,
                    instruments=sizes,
                    cancel=token,
                    sectors=sectors,
                )

            def check(fold: dict[str, Any], panel: Any) -> None:
                fold_check.precheck_fold(
                    settings, request, whole, info["fingerprint"], fold, panel, prechecks, token,
                    report,
                )  # fmt: skip

            walked = _walk_forward(
                folds, times, df, spec, combos, base_config, whole.initial_cash, simulate,
                objective, min_trades, threads, token, report, parity, check,
            )  # fmt: skip
            return _finish_walk_forward(
                settings, store, request, run_id, spec, walk, walked, prechecks, whole, combos,
                objective, min_trades, len(times), warnings, began, token, report, inputs,
            )  # fmt: skip

        steps: list[dict[str, Any]] = []
        seconds: dict[int, float] = {}
        kept: list[tuple[tuple[bool, bool, bool, float, int], dict[str, Any]]] = []

        def hand_out(index: int, params: Combo) -> None:
            token.check()
            report("search", 100.0 * index / len(combos), f"{index + 1}/{len(combos)} {params}")

        def run(index: int, params: Combo) -> Step:
            token.check()
            started = time.monotonic()
            row: dict[str, Any] = {
                "index": index,
                "params": params,
                "error": first_error if index == 0 else None,
                "train": None,
                "test": None,
                "train_metrics": None,
                "test_metrics": None,
                "trades": None,
                "eligible": False,
            }
            results: dict[str, Any] = {}
            if row["error"] is None:
                frame = df.slice_time()  # its own DataFrame: df['x'] = ... stays in it
                pristine = parity.pristine(frame)
                try:
                    weights = evaluate(spec, frame, params)
                except CancelledError:
                    raise
                except Exception as exc:  # stored in the step; the sweep goes on
                    row["error"] = f"{type(exc).__name__}: {exc}"
                    return row, {}, time.monotonic() - started
                parity.verify(pristine, weights, params)  # a difference ends the run
                try:
                    for name, config in configs.items():
                        results[name] = _core.simulate(
                            frame,
                            weights,
                            profile,
                            config=config,
                            risk=risk,
                            instruments=sizes,
                            cancel=token,
                            sectors=sectors,
                        )
                except CancelledError:
                    raise
                except Exception as exc:  # stored in the step; the sweep goes on
                    row["error"] = f"{type(exc).__name__}: {exc}"
                    results = {}
            for name, result in results.items():
                metrics = dict(result.metrics)
                row[name] = metrics.get(objective)
                row[f"{name}_metrics"] = metrics
            if results:
                trades = row["train_metrics"].get("trades") or 0
                row["trades"] = trades
                row["eligible"] = row["train"] is not None and trades >= min_trades
            return row, results, time.monotonic() - started

        def keep(row: dict[str, Any], results: dict[str, Any], took: float) -> None:
            steps.append(row)
            seconds[row["index"]] = took
            tag = backtest_service.params_hash(row["params"])
            text = backtest_service.canonical_json(row["params"])
            store.add_step(run_id, step_row(row, tag, text, took))
            if top_k and row["error"] is None:
                kept.append((_rank_key(row, objective), results))
                kept.sort(key=lambda pair: pair[0])
                del kept[top_k:]

        _sweep(combos, threads, hand_out, run, keep)
        steps.sort(key=lambda step: step["index"])
        ranked = rank_steps(steps, objective)
        best = ranked[0] if ranked and ranked[0]["rank"] == 1 else None
        if best is not None and not any(c["index"] == best["index"] for c in prechecks):
            token.check()
            report("check", 100.0, "look-ahead pre-check of the best step")
            _precheck(settings, request, whole, best["index"], best["params"], prechecks, token)

        artifacts: list[tuple[str, str, str, str, bytes]] = []
        for (*_, index), results in kept:
            tag = backtest_service.params_hash(combos[index])
            for name, result in results.items():
                variant = "main" if no_split else name
                for kind in ("equity", "trades"):
                    table = backtest_service.iso_table(getattr(result, kind))
                    if table is not None:
                        artifacts.append((tag, variant, kind, "parquet+zstd", _parquet(table)))

        summary = overfit_indicators(ranked, len(combos), no_split, objective)
        summary.update(
            {
                "objective": objective,
                "best_params": dict(best["params"]) if best is not None else None,
                "label": IN_SAMPLE_ONLY if no_split else None,
                "split_time": _iso(times[split_at]) if split_at is not None else None,
                "min_trades": min_trades,
                "eligible": sum(1 for s in ranked if s["eligible"]),
                "errors": sum(1 for s in ranked if s["error"] is not None),
                "top_k_artifacts": top_k,
            }
        )
        duration = int((time.monotonic() - began) * 1000)
        diagnostics: dict[str, Any] = {
            "bars": len(times),
            "combinations": len(combos),
            "prechecks": prechecks,
        }
        if warnings:
            diagnostics["warnings"] = warnings
        note = _reuse_note(request, inputs, run_id, diagnostics)
        store.finish_run(
            run_id,
            "succeeded",
            duration,
            metrics=summary,
            diagnostics=diagnostics,
            series={"steps": ranked},
            artifacts=artifacts,
            steps=_step_rows(steps, seconds),
        )
        report("done", 100.0, "")
        chosen = next((s for s in ranked if s["eligible"]), None)
        out: dict[str, Any] = {
            "run_id": run_id,
            "alpha": spec.name,
            "summary": summary,
            "best_params": chosen["params"] if chosen else None,
            "duration_ms": duration,
        }
        if warnings:
            out["warnings"] = warnings
        if note:
            out["not_reused"] = note
        return out
    except BaseException as exc:
        cancelled = isinstance(exc, CancelledError)
        store.finish_run(
            run_id, "cancelled" if cancelled else "failed", int((time.monotonic() - began) * 1000),
            error=None if cancelled else f"{type(exc).__name__}: {exc}",
        )  # fmt: skip
        raise
