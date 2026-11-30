"""Parity of an in-process evaluation with a fresh process (Spec 06 section 3.6).

The look-ahead check evaluates the alpha in fresh processes only, so it cannot see a value the
alpha keeps from earlier runs of the process that runs the backtest or the optimization. With the
check on, the weights that process simulates are compared, row by row, with those of a fresh
process on the same frame before anything is stored.
"""

from __future__ import annotations

import math
from typing import Any

from vector_trading.errors import LookaheadBiasError
from vector_trading.services import check, check_process


def _same(a: Any, b: Any, atol: float, rtol: float) -> bool:
    """One weight of the run and of the fresh process agree: both null, both NaN, or two
    numbers within the check's tolerance. Null against a number is a difference."""
    if a is None or b is None:
        return a is None and b is None
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return check.matches(a, b, atol, rtol)


def same_as_fresh(
    frame: Any,
    weights: Any,
    fresh: list[Any],
    fresh_dtype: str | None,
    options: check.CheckOptions | None = None,
) -> None:
    """Raise :class:`LookaheadBiasError` unless ``weights``, the alpha's weights on ``frame``
    evaluated in this process, are ``fresh``, those of the same rows evaluated by a fresh process
    (:mod:`check_process`), row by row in the same order, with the check's tolerance. An alpha
    that gives other weights here than in a fresh process keeps values from earlier runs, which
    the look-ahead check (one fresh process per evaluation) cannot see."""
    options = options or check.CheckOptions()
    values = weights.to_list()
    bad: int | None
    if weights.dtype != fresh_dtype or len(values) != len(fresh):
        bad = 0
    else:
        bad = next(
            (
                i
                for i, (a, b) in enumerate(zip(values, fresh, strict=True))
                if not _same(a, b, options.atol, options.rtol)
            ),
            None,
        )
    if bad is None:
        return
    where = ""
    if bad < len(frame):
        symbol = frame["symbol"].to_list()[bad]
        moment = frame["datetime"].to_list()[bad]
        here = values[bad] if bad < len(values) else None
        there = fresh[bad] if bad < len(fresh) else None
        where = (
            f" at {check._stamp(moment)} the weight of {symbol} is {here} in this run and {there} "
            f"in a fresh process (types {weights.dtype} and {fresh_dtype})."
        )
    raise LookaheadBiasError(
        "Look-ahead pre-check: FAIL. The alpha gives other weights in this run than in a fresh "
        f"process:{where} It keeps values from earlier runs (in another module, an operator's "
        "attribute or an imported module), which the look-ahead check cannot test. Make the "
        "weights depend only on df and the parameters; --no-check skips the pre-check."
    )


def fresh_weights(
    spec: Any,
    frame: Any,
    params: dict[str, Any] | None,
    cancel: Any = None,
    request: check_process.Request | None = None,
) -> tuple[list[Any], str]:
    """``(weights, dtype)`` of ``spec`` on ``frame`` with ``params``, evaluated by a fresh
    process, as the check evaluates it. ``frame`` must not have been given to the alpha yet.
    ``request`` is :func:`check_process.build_request` of ``spec``, made once per run."""
    request = request or check_process.build_request(spec)
    dtype, weights, _ = check_process.evaluate_in_child(
        request, frame.slice_time(), check._given(spec, params), cancel
    )
    return weights, dtype


def verify_run(frame: Any, weights: Any, fresh: dict[str, Any]) -> None:
    """:func:`same_as_fresh` of a run whose pre-check kept its fresh weights in ``fresh``
    (``check.run_check``'s ``keep``); nothing when the pre-check kept none (check off)."""
    if "weights" in fresh:
        same_as_fresh(frame, weights, fresh["weights"], fresh["dtype"])
