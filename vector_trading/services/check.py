"""The prefix test and the lookback measurement of Spec 06.

The prefix test: an alpha must give the same weight at a bar whether or not later bars exist.
The lookback measurement: the smallest window of past bars that gives the same weight as the
whole history. Both run the alpha; neither reads its code.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Generator, Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading import _core, ta
from vector_trading.errors import ConfigError, LookaheadBiasError
from vector_trading.host import resolve_params
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check_process
from vector_trading.services import data as data_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings

#: Candidate windows of the lookback measurement (Spec 06 section 4.1).
FIRST_CANDIDATE = 32
LOOKBACK_SAMPLES = 10
MAX_MISMATCHES = 20
#: The sampled part of the timeline (Spec 06 section 3.2).
SAMPLE_FROM, SAMPLE_TO = 0.40, 0.95
#: Up to this many tested bars, the whole run's weights are read at those bars only.
FEW_BARS = 32


@dataclass(frozen=True)
class CheckOptions:
    """How ``vth check`` tests (Spec 06 section 8)."""

    samples: int = 30
    full: bool = False
    lookback: bool = True
    max_lookback: int = 2048
    atol: float = 1e-9
    rtol: float = 1e-6

    @classmethod
    def from_request(cls, request: dict[str, Any]) -> CheckOptions:
        """The options under the request's ``check`` key; a missing key keeps its default."""
        options = cls(**(request.get("check") or {}))
        for name in ("samples", "max_lookback"):
            value = getattr(options, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ConfigError(f"{name} must be a whole number of at least 1, got {value!r}.")
        for name in ("atol", "rtol"):
            value = getattr(options, name)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ConfigError(f"{name} must be a number, got {value!r}.")
            if not math.isfinite(value) or value < 0:
                raise ConfigError(f"{name} must be zero or more, got {value!r}.")
        return options


@dataclass(frozen=True)
class Mismatch:
    """One weight that changed when the bars after ``datetime`` were removed."""

    datetime: str
    symbol: str
    full_value: float | None
    prefix_value: float | None


@dataclass(frozen=True)
class CheckReport:
    """The result of ``vth check`` (Spec 06 section 7)."""

    alpha: str
    params: dict[str, Any]
    data_fingerprint: str
    prefix_status: str  # "PASS" | "FAIL" | "SKIP"
    prefix_bars_tested: int
    prefix_mismatches: tuple[Mismatch, ...]  # the first 20
    lookback_status: str  # "OK" | "UNBOUNDED" | "DECLARED_TOO_SMALL" | "SKIP"
    lookback_measured: int | None
    lookback_declared: int | None
    worst_difference: float | None
    alpha_eval_seconds: float  # one full evaluation
    rows_checked: int
    message: str

    def ok(self) -> bool:
        """Prefix test passed and the declared lookback is not smaller than the measured one."""
        return self.prefix_status == "PASS" and self.lookback_status != "DECLARED_TOO_SMALL"

    def to_dict(self) -> dict[str, Any]:
        """The JSON form: every field, ``ok`` and ``causal`` (the prefix test passed)."""
        out = asdict(self)
        out["prefix_mismatches"] = [asdict(m) for m in self.prefix_mismatches]
        out["ok"] = self.ok()
        out["causal"] = self.prefix_status == "PASS"
        return out


def _number(value: float | None) -> float:
    """``null`` (and NaN) count as ``0.0``."""
    if value is None or math.isnan(value):
        return 0.0
    return value


def difference(a: float | None, b: float | None) -> float:
    """``abs(a - b)`` with ``null`` as ``0.0``."""
    return abs(_number(a) - _number(b))


def matches(a: float | None, b: float | None, atol: float, rtol: float) -> bool:
    """``abs(a - b) <= atol + rtol * abs(b)`` with ``null`` as ``0.0`` (Spec 06 section 2)."""
    return difference(a, b) <= atol + rtol * abs(_number(b))


def sample_indices(bars: int, k: int) -> list[int]:
    """``k`` bar indices evenly spaced between 40% and 95% of ``bars`` bar times, plus the last
    one that has a bar after it, ascending. The same for the same ``bars`` and ``k``."""
    if bars < 2:
        return []
    last = bars - 2
    lo = min(int(SAMPLE_FROM * (bars - 1)), last)
    hi = min(int(SAMPLE_TO * (bars - 1)), last)
    picks = {lo + i * (hi - lo) // (k - 1) for i in range(k)} if k > 1 else {lo}
    picks.add(last)
    return sorted(picks)


def lookback_candidates(max_lookback: int) -> list[int]:
    """32, 64, ... up to ``max_lookback``, which is itself the last candidate."""
    candidates: list[int] = []
    size = FIRST_CANDIDATE
    while size < max_lookback:
        candidates.append(size)
        size *= 2
    candidates.append(max_lookback)
    return candidates


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _given(spec: Any, params: dict[str, Any] | None) -> dict[str, Any]:
    """The parameters the caller gave, without a value that is the default object of the loaded
    module itself (the optimizer passes ``spec.defaults``): that one is taken from each fresh
    module, which gives an equal value."""
    defaults = spec.defaults
    return {
        name: value
        for name, value in (params or {}).items()
        if not (name in defaults and value is defaults[name])
    }


class _Alpha:
    """The alpha bound to the parameters its caller gave and the loaded panel. ``params`` are
    the resolved parameters the report shows. Every evaluation runs in a new process
    (``check_process``), so no value one evaluation keeps anywhere in a process reaches the
    next one."""

    def __init__(
        self, spec: Any, panel: Any, given: dict[str, Any] | None, cancel: Any = None
    ) -> None:
        self.spec = spec
        self.panel = panel
        self.params = resolve_params(spec, given)
        self.given = _given(spec, given)
        self.cancel = cancel
        self.request = check_process.build_request(spec)
        self.times: list[datetime] = sorted(set(panel["datetime"].to_list()))
        self.seconds = 0.0
        self.full: list[Any] | None = None
        self.dtype: str | None = None

    def run(self, df: Any) -> tuple[Any, list[Any]]:
        """``(frame, weights)``: ``alpha(frame)`` on ``frame``, a copy of ``df``, evaluated by a
        new process that loaded the alpha again. The defaults come from that process's own
        module; the parameters the caller gave keep their values."""
        found = self.run_then_at(df, [])
        try:
            frame, weights = next(found)
        finally:
            found.close()
        return frame, weights

    def rows(self, df: Any) -> list[tuple[datetime, str, float | None]]:
        """``(datetime, symbol, weight)`` for every row of ``alpha(df)`` (see :meth:`run`)."""
        return _all_rows(*self.run(df))

    def rows_at(self, df: Any, moments: list[datetime]) -> dict[tuple[datetime, str], float | None]:
        """The weights of ``alpha(df)`` (see :meth:`run`) at ``moments``, by ``(moment,
        symbol)``: the rows of :meth:`rows` whose datetime is one of ``moments``, a later row
        of the same key winning. Only those rows are made into Python objects (see
        :func:`_rows_of_bar`)."""
        frame, values = self.run(df)
        self.full = values
        return _rows_at_bars(frame, values, moments)

    def at(self, first: int | None, last: int) -> dict[str, float | None]:
        """The weights at bar ``last`` of the alpha run on bars ``first..last``, by symbol."""
        return self.at_many([(first, last)])[0]

    def at_many(self, spans: list[tuple[int | None, int]]) -> list[dict[str, float | None]]:
        """:meth:`at` of each ``(first, last)`` of ``spans``, in their order."""
        return list(self.at_each(spans))

    def at_each(
        self, spans: list[tuple[int | None, int]]
    ) -> Generator[dict[str, float | None], None, None]:
        """:meth:`at` of each ``(first, last)`` of ``spans``, in their order, several processes
        at once. A caller that stops early stops the processes of the later spans, and their
        errors are never raised.

        Only the rows of bar ``last`` are kept, chosen by their UTC nanoseconds (see
        :func:`_rows_of_bar`), so the datetimes of the other rows are never made into Python
        objects. A frame is cut only when a process is about to take it, so only the frames of
        the running processes are held."""
        return self.run_then_at(None, spans)

    def run_then_at(
        self, df: Any, spans: list[tuple[int | None, int]]
    ) -> Generator[Any, None, None]:
        """``(frame, weights)`` of :meth:`run` on ``df`` unless it is ``None``, then
        :meth:`at_each` of ``spans``, from one stream of evaluations: the processes of the
        first spans start while that of ``df`` runs, each its own fresh process, and the
        results and the first failure come in this order."""
        whole = (df.slice_time() for _ in range(df is not None))
        cuts = ((None if i is None else self.times[i], self.times[j]) for i, j in spans)
        frames = itertools.chain(whole, (self.panel.slice_time(start=s, end=e) for s, e in cuts))
        results = check_process.evaluate_many(self.request, frames, self.given, self.cancel)
        try:
            for frame, (dtype, weights, seconds) in itertools.islice(results, df is not None):
                self.seconds = seconds
                self.dtype = dtype
                yield frame, weights
            for (_, last), (frame, (_, values, _)) in zip(spans, results, strict=False):
                at_moment = _rows_of_bar(frame["datetime"], self.times[last])
                rows = zip(at_moment, frame["symbol"].to_list(), values, strict=True)
                yield {symbol: value for keep, symbol, value in rows if keep}
        finally:
            results.close()


def _all_rows(frame: Any, values: list[Any]) -> list[tuple[datetime, str, float | None]]:
    """``(datetime, symbol, weight)`` of every row of ``frame``."""
    times = frame["datetime"].to_list()
    return list(zip(times, frame["symbol"].to_list(), values, strict=True))


def _rows_at_bars(
    frame: Any, values: list[Any], moments: list[datetime]
) -> dict[tuple[datetime, str], float | None]:
    """The rows of :func:`_all_rows` at ``moments`` (see :meth:`_Alpha.rows_at`)."""
    symbols = frame["symbol"].to_list()
    times = frame["datetime"]
    found: dict[tuple[datetime, str], float | None] = {}
    for moment in moments:
        keep = _rows_of_bar(times, moment)
        for at_moment, symbol, value in zip(keep, symbols, values, strict=True):
            if at_moment:
                found[(moment, symbol)] = value
    return found


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
#: The first and last UTC nanosecond a frame holds, and compares its datetimes with.
_FIRST_NS, _LAST_NS = -(2**63), 2**63 - 1


def _rows_of_bar(times: Any, moment: datetime) -> list[bool]:
    """For each row of the datetime column ``times``, whether its datetime is ``moment``. A
    row's datetime is its UTC nanoseconds truncated to the microsecond, so it is ``moment``
    when its nanoseconds are those of ``moment`` or up to 999 more. Both ends are kept inside
    the range of a frame: the microsecond of a bar at either end reaches past it."""
    ns = _nanoseconds(moment)
    keep: list[bool] = (
        (times >= max(ns, _FIRST_NS)) & (times <= min(ns + 999, _LAST_NS))
    ).to_list()
    return keep


def _nanoseconds(moment: datetime) -> int:
    """UTC nanoseconds of an aware ``datetime``, as the engine reads one."""
    return (moment - _EPOCH) // timedelta(microseconds=1) * 1_000


@dataclass(frozen=True)
class _Prefix:
    status: str
    bars_tested: int
    rows_checked: int
    mismatches: tuple[Mismatch, ...]
    first: Mismatch | None


def _tested(alpha: _Alpha, options: CheckOptions) -> list[int]:
    """The bar indices the prefix test runs at."""
    bars = len(alpha.times)
    return list(range(bars)) if options.full else sample_indices(bars, options.samples)


def _full_weights(
    alpha: _Alpha, frame: Any, values: list[Any], tested: list[int]
) -> dict[tuple[datetime, str], float | None]:
    """The whole run's weights by ``(datetime, symbol)``, at least at the ``tested`` bars."""
    alpha.full = values
    if len(tested) > FEW_BARS:
        return {(when, symbol): value for when, symbol, value in _all_rows(frame, values)}
    return _rows_at_bars(frame, values, [alpha.times[index] for index in tested])


def _full_and_prefix(
    alpha: _Alpha, panel: Any, tested: list[int], options: CheckOptions
) -> tuple[float, _Prefix]:
    """The whole run's evaluation seconds and the prefix test at the ``tested`` bars, from one
    stream of evaluations (:meth:`_Alpha.run_then_at`)."""
    found = alpha.run_then_at(panel, [(None, i) for i in tested])
    try:
        frame, values = next(found)
        full = _full_weights(alpha, frame, values, tested)
        return alpha.seconds, _prefix_test(alpha, full, tested, options, found)
    finally:
        found.close()


def _prefix_test(
    alpha: _Alpha,
    full: dict[tuple[datetime, str], float | None],
    tested: list[int],
    options: CheckOptions,
    results: Iterator[dict[str, float | None]],
) -> _Prefix:
    if not tested:
        return _Prefix("SKIP", 0, 0, (), None)
    mismatches: list[Mismatch] = []
    first: Mismatch | None = None
    rows = 0
    for index, found_at in zip(tested, results, strict=True):
        moment = alpha.times[index]
        for symbol, value in sorted(found_at.items()):
            rows += 1
            other = full[(moment, symbol)]
            if matches(value, other, options.atol, options.rtol):
                continue
            found = Mismatch(_stamp(moment), symbol, other, value)
            first = first or found
            if len(mismatches) < MAX_MISMATCHES:
                mismatches.append(found)
    status = "FAIL" if first else "PASS"
    return _Prefix(status, len(tested), rows, tuple(mismatches), first)


@dataclass(frozen=True)
class _Lookback:
    status: str
    measured: int | None
    worst: float | None
    largest_tested: int | None


def _measure_lookback(alpha: _Alpha, options: CheckOptions) -> _Lookback:
    times = sample_indices(len(alpha.times), LOOKBACK_SAMPLES)
    reference: dict[int, dict[str, float | None]] = {}
    worst: float | None = None
    largest: int | None = None
    for size in lookback_candidates(options.max_lookback):
        # A window must drop at least one earlier bar, or it is the whole history.
        tested = [index for index in times if index >= size]
        if not tested:
            break
        largest = size
        worst = 0.0
        passed = True
        spans: list[tuple[int | None, int]] = []
        for index in tested:
            if index not in reference:
                spans.append((None, index))
            spans.append((index - size + 1, index))
        found = alpha.at_each(spans)
        for index in tested:
            if index not in reference:
                reference[index] = next(found)
            ref = reference[index]
            win = next(found)
            for symbol, value in sorted(ref.items()):
                worst = max(worst, difference(win.get(symbol), value))
                passed = passed and matches(win.get(symbol), value, options.atol, options.rtol)
            if not passed:
                break
        found.close()
        if passed:
            return _Lookback("OK", size, worst, largest)
    if largest is None:
        return _Lookback("SKIP", None, None, None)
    return _Lookback("UNBOUNDED", None, worst, largest)


def _lookback_status(found: _Lookback, declared: int | None) -> str:
    """``DECLARED_TOO_SMALL`` when the declared lookback is below the measured one; for an
    unbounded alpha, when a tested window at least as long as the declared one failed."""
    if declared is None or found.status == "SKIP":
        return found.status
    if found.measured is not None and declared < found.measured:
        return "DECLARED_TOO_SMALL"
    tested = found.largest_tested
    if found.measured is None and tested is not None and declared <= tested:
        return "DECLARED_TOO_SMALL"
    return found.status


def _cumulative_operators() -> list[str]:
    return sorted(op["name"] for op in ta.list_operators() if op.get("memory") == "cumulative")


def _prefix_message(prefix: _Prefix) -> str:
    if prefix.status == "PASS":
        return "No look-ahead found: weights do not change when later bars are removed."
    if prefix.first is None:
        return "Prefix test skipped: the panel needs at least two bar times."
    bad = prefix.first
    return (
        f"The alpha uses future data: at {bad.datetime} the weight of {bad.symbol} is "
        f"{bad.full_value} with the later bars and {bad.prefix_value} without them. Look for "
        "whole-column statistics, negative shifts or a custom operator that normalizes by the "
        "full sample."
    )


def _lookback_message(
    status: str, found: _Lookback, declared: int | None, options: CheckOptions
) -> str:
    if not options.lookback:
        return "Lookback measurement skipped (--no-lookback)."
    if status == "SKIP":
        return (
            f"Lookback measurement skipped: the panel is too short to test a window of "
            f"{FIRST_CANDIDATE} bars at the sampled times."
        )
    if status == "OK":
        return f"Measured lookback: {found.measured} bars."
    if status == "DECLARED_TOO_SMALL":
        needs = (
            f"{found.measured} bars"
            if found.measured is not None
            else f"more than {found.largest_tested} bars"
        )
        return (
            f"The alpha declares lookback={declared}, but it needs {needs}: paper trading with "
            "the declared buffer would trade differently from the backtest."
        )
    return (
        f"Unbounded lookback: no window up to {found.largest_tested} bars gives the weights of "
        "the whole history, so the output depends on the start of the data. Cumulative "
        f"operators in the library: {', '.join(_cumulative_operators()) or 'none'}. Paper and "
        "live trading need lookback= declared on the alpha."
    )


_LOADED: ContextVar[tuple[Any, str] | None] = ContextVar("check_loaded_window", default=None)


@contextmanager
def loaded_window(panel: Any, fingerprint: str) -> Iterator[None]:
    """Inside this block :func:`run_check` uses ``panel`` as the loaded window of its request
    and ``fingerprint`` as that of its dataset, instead of reading either again. Only a caller
    that has just loaded the window of the very request it checks uses it."""
    token = _LOADED.set((panel, fingerprint))
    try:
        yield
    finally:
        _LOADED.reset(token)


_HOOKS: ContextVar[tuple[Any, dict[str, Any] | None] | None] = ContextVar(
    "check_run_hooks", default=None
)


@contextmanager
def run_hooks(cancel: Any, keep: dict[str, Any] | None) -> Iterator[None]:
    """Inside this block :func:`run_check` uses ``cancel`` and ``keep`` when its caller gives
    none (the pre-checks of a backtest and an optimization)."""
    token = _HOOKS.set((cancel, keep))
    try:
        yield
    finally:
        _HOOKS.reset(token)


def run_check(
    settings: Settings,
    request: dict[str, Any],
    cancel: Any = None,
    keep: dict[str, Any] | None = None,
) -> CheckReport:
    """Run the prefix test and the lookback measurement on all loaded data. ``request`` is a
    run request; its optional ``check`` mapping holds the :class:`CheckOptions`. Inside
    :func:`loaded_window` the given window and fingerprint are used, so neither is read again.
    ``cancel`` stops the evaluation processes. A ``keep`` mapping receives the whole run's
    weights of every row as ``"weights"`` and their type as ``"dtype"`` (see
    :func:`vector_trading.services.parity.same_as_fresh`)."""
    options = CheckOptions.from_request(request)
    hooks = _HOOKS.get()
    _HOOKS.set(None)
    if hooks is not None:
        cancel = cancel if cancel is not None else hooks[0]
        keep = keep if keep is not None else hooks[1]
    spec = backtest_service.resolve_alpha(settings, request)
    dataset = backtest_service.dataset_for(settings, spec, request)
    loaded = _LOADED.get()
    _LOADED.set(None)
    panel, fingerprint = (None, None) if loaded is None else loaded
    if panel is None:
        panel, _ = window_service.load_window(settings, dataset, request)
    alpha = _Alpha(spec, panel, request.get("params"), cancel)
    tested = _tested(alpha, options)
    eval_seconds, prefix = _full_and_prefix(alpha, panel, tested, options)
    if keep is not None:
        keep["weights"] = alpha.full
        keep["dtype"] = alpha.dtype
    declared = spec.lookback
    found = _Lookback("SKIP", None, None, None)
    if options.lookback:
        found = _measure_lookback(alpha, options)
    status = _lookback_status(found, declared)
    message = " ".join(
        (_prefix_message(prefix), _lookback_message(status, found, declared, options))
    )
    return CheckReport(
        alpha=spec.name,
        params=alpha.params,
        data_fingerprint=(
            fingerprint
            if fingerprint is not None
            else data_service.dataset_info(settings, dataset)["fingerprint"]
        ),
        prefix_status=prefix.status,
        prefix_bars_tested=prefix.bars_tested,
        prefix_mismatches=prefix.mismatches,
        lookback_status=status,
        lookback_measured=found.measured,
        lookback_declared=declared,
        worst_difference=found.worst,
        alpha_eval_seconds=eval_seconds,
        rows_checked=prefix.rows_checked,
        message=message,
    )


def precheck(
    settings: Settings,
    request: dict[str, Any],
    config: _core.BacktestConfig,
    panel: Any = None,
    fingerprint: str | None = None,
    cancel: Any = None,
    keep: dict[str, Any] | None = None,
) -> int | None:
    """The prefix test of Spec 06 on ``config.check_samples`` bars, before anything is simulated.
    Returns the bars it sampled, or ``None`` when ``config.check`` is off or the panel is too
    short to test. Raises :class:`LookaheadBiasError` when the alpha uses future data. ``panel``
    and ``fingerprint``, when given, are the loaded window of ``request`` and the fingerprint of
    its dataset, ``cancel`` and ``keep`` are passed to :func:`run_check`."""
    if not config.check:
        return None
    options = {"samples": config.check_samples, "lookback": False}
    checked = {**request, "check": options}
    if panel is None or fingerprint is None:
        window: Any = nullcontext()
    else:
        window = loaded_window(panel, fingerprint)
    with run_hooks(cancel, keep), window:
        report = run_check(settings, checked)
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


def check_alpha(settings: Settings, request: dict[str, Any]) -> dict[str, Any]:
    """:func:`run_check` as JSON: the :class:`CheckReport` fields with ``ok``, ``causal``,
    ``message`` and ``rows_checked``."""
    return run_check(settings, request).to_dict()
