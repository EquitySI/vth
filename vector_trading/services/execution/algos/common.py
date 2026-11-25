"""Shared pure rules of the built-in algorithms (Spec 35 section 8).

One copy of each rule: the step check, the TWAP grid, the floor-to-step split with the
remainder on the last slice, the uniform weights and the market-or-capped-limit child.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from typing import Any

from vector_trading.connectors.models import Constraints, OrderType, TimeInForce
from vector_trading.services.execution.errors import ExecutionParam, ExecutionSliceTooSmall
from vector_trading.services.execution.models import (
    Child,
    Decision,
    ParentOrder,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
)
from vector_trading.services.execution.plan import floor_to_step, largest_workable_n

__all__ = [
    "OptionValues",
    "check_parent",
    "grid",
    "one_slice",
    "parse_options",
    "resolve_standard",
    "slice_too_small",
    "standard_slices",
    "uniform_weights",
    "vwap_slices",
]

#: A normalized options mapping: ints, decimal strings parsed to ``Decimal`` and strings.
OptionValues = dict[str, Any]

_WEIGHT_PLACES = Decimal("1e-18")


def _param(field: str, value: Any, message: str) -> ExecutionParam:
    return ExecutionParam(message, details={"field": field, "value": str(value)})


def parse_options(algo: str, schema: Mapping[str, str], options: Mapping[str, Any]) -> OptionValues:
    """Validate and normalize one parent's options against ``schema``."""
    unknown = sorted(set(options) - set(schema))
    if unknown:
        raise _param(
            unknown[0],
            options[unknown[0]],
            f"algorithm '{algo}' has no option '{unknown[0]}'. "
            f"Known options: {', '.join(sorted(schema)) or 'none'}.",
        )
    values: OptionValues = {}
    for key in sorted(options):
        value = options[key]
        kind = schema[key]
        if kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise _param(key, value, f"option '{key}' of '{algo}' must be an int.")
            values[key] = value
        elif kind == "decimal":
            if isinstance(value, (bool, float)):
                raise _param(key, value, f"option '{key}' of '{algo}' must be a decimal string.")
            if isinstance(value, Decimal):
                values[key] = value
            elif isinstance(value, (int, str)):
                try:
                    values[key] = Decimal(str(value))
                except ArithmeticError:
                    raise _param(
                        key, value, f"option '{key}' of '{algo}' is not a decimal."
                    ) from None
            else:
                raise _param(key, value, f"option '{key}' of '{algo}' must be a decimal string.")
        elif kind == "str":
            if not isinstance(value, str) or not value:
                raise _param(key, value, f"option '{key}' of '{algo}' must be a non-empty string.")
            values[key] = value
        elif kind == "enum":
            if not isinstance(value, str):
                raise _param(key, value, f"option '{key}' of '{algo}' must be an enum string.")
            values[key] = value
        else:  # pragma: no cover - a built-in schema is a constant
            raise ExecutionParam(
                f"algorithm '{algo}' declares an unknown option kind '{kind}' for '{key}'.",
                details={"field": key, "value": kind, "algo": algo},
            )
    return values


def check_parent(parent: ParentOrder, constraints: Constraints) -> None:
    """The parent's own arithmetic: symbol, step size, tick size and limit positivity."""
    if parent.symbol != constraints.symbol:
        raise _param(
            "symbol",
            parent.symbol,
            f"the parent is for '{parent.symbol}' but the instrument is '{constraints.symbol}'.",
        )
    step = constraints.step_size
    if step <= 0:
        raise _param("step_size", step, f"step_size must be > 0, got {step}.")
    if parent.qty % step != 0:
        lower = floor_to_step(parent.qty, step)
        upper = lower + step
        raise _param(
            "qty",
            parent.qty,
            f"qty {parent.qty} is not a multiple of step_size {step}; the nearest multiples "
            f"are {lower} and {upper}. A parent is never rounded silently.",
        )
    if parent.limit_price is not None:
        tick = constraints.tick_size
        if tick <= 0:
            raise _param("tick_size", tick, f"tick_size must be > 0, got {tick}.")
        if parent.limit_price % tick != 0:
            raise _param(
                "limit_price",
                parent.limit_price,
                f"limit_price {parent.limit_price} is not a multiple of tick_size {tick}.",
            )


def one_slice(parent: ParentOrder, algo: str) -> tuple[datetime, ...]:
    """The single due time of ``market``/``limit``; any supplied interval is ignored.

    These algorithms take one slice at ``window.start`` and never read the interval, so ``None``
    and any positive value behave the same.
    """
    del algo
    return (parent.window.start,)


def grid(parent: ParentOrder, algo: str) -> tuple[datetime, ...]:
    """``start + i * interval`` for ``i`` in ``0 .. n-1``, ``n = floor(span / interval)``."""
    interval = parent.window.require_interval(algo)
    span = parent.window.end - parent.window.start
    n = int(span // interval)
    if n < 1:
        raise _param(
            "interval",
            interval,
            f"algorithm '{algo}' needs at least one slice in the window; --interval "
            f"{interval} is longer than the window {span}. Pass a shorter --interval.",
        )
    return tuple(parent.window.start + interval * index for index in range(n))


def standard_slices(
    parent: ParentOrder,
    constraints: Constraints,
    *,
    algo: str,
    price_rule: PriceRule,
    price: Decimal | None,
) -> tuple[Slice, ...]:
    """The TWAP split: ``floor_to_step(qty / n)`` each, the remainder on the last slice."""
    times = grid(parent, algo)
    n = len(times)
    step = constraints.step_size
    qty = floor_to_step(parent.qty / Decimal(n), step)
    if qty < constraints.min_qty or qty <= 0:
        max_n = largest_workable_n(
            qty=parent.qty,
            step=step,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            reference_price=parent.limit_price,
            n=n,
        )
        raise slice_too_small(
            algo=algo,
            qty=qty,
            n=n,
            max_n=max_n,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            symbol=parent.symbol,
        )
    slices: list[Slice] = []
    allocated = Decimal("0")
    for index, due in enumerate(times):
        slice_qty = parent.qty - allocated if index == n - 1 else qty
        allocated += slice_qty
        slices.append(
            Slice(
                index=index,
                due_at=due,
                qty=slice_qty,
                price_rule=price_rule,
                price=price,
            )
        )
    return tuple(slices)


def uniform_weights(n: int) -> tuple[Decimal, ...]:
    """``1/n`` each, with the rounding remainder on the last weight so the sum is exactly 1."""
    if n < 1:
        raise ValueError("n must be >= 1")
    weight = (Decimal("1") / Decimal(n)).quantize(_WEIGHT_PLACES, rounding=ROUND_DOWN)
    weights = [weight] * (n - 1)
    weights.append(Decimal("1") - weight * (n - 1))
    return tuple(weights)


def vwap_slices(
    parent: ParentOrder,
    constraints: Constraints,
    weights: Sequence[Decimal],
    *,
    algo: str,
    price_rule: PriceRule,
    price: Decimal | None,
) -> tuple[Slice, ...]:
    """``floor_to_step(qty * w_i)`` each, the remainder on the last slice."""
    times = grid(parent, algo)
    if len(weights) != len(times):
        raise ExecutionParam(
            f"algorithm '{algo}' built {len(weights)} weights for {len(times)} slices.",
            details={"algo": algo, "field": "profile", "value": str(len(weights))},
        )
    step = constraints.step_size
    quantities = [floor_to_step(parent.qty * weight, step) for weight in weights[:-1]]
    allocated = sum(quantities, Decimal("0"))
    quantities.append(parent.qty - allocated)
    smallest = min(quantities)
    if smallest <= 0 or smallest < constraints.min_qty:
        max_n = largest_workable_n(
            qty=parent.qty,
            step=step,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            reference_price=parent.limit_price,
            n=len(times),
        )
        raise slice_too_small(
            algo=algo,
            qty=smallest,
            n=len(times),
            max_n=max_n,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            symbol=parent.symbol,
        )
    return tuple(
        Slice(
            index=index,
            due_at=times[index],
            qty=quantities[index],
            price_rule=price_rule,
            price=price,
            weight=weights[index],
        )
        for index in range(len(times))
    )


def slice_too_small(
    *,
    algo: str,
    qty: Decimal,
    n: int,
    max_n: int,
    min_qty: Decimal,
    min_notional: Decimal,
    symbol: str,
) -> ExecutionSliceTooSmall:
    """The one error for a slice below ``min_qty``, naming the largest workable ``n``."""
    message = (
        f"algorithm '{algo}' plans a slice of {qty} for {symbol}, below min_qty {min_qty}"
        if qty < min_qty
        else (f"algorithm '{algo}' plans a slice of {qty} for {symbol}, below the venue minimums")
    )
    if max_n >= 1:
        message += (
            f"; {max_n} slices is the largest workable count. Use a longer --interval or a "
            "larger parent."
        )
    else:
        message += (
            f"; no slice count works: qty is too small to trade at all (min_qty {min_qty}, "
            f"min_notional {min_notional})."
        )
    return ExecutionSliceTooSmall(
        message,
        details={
            "qty": str(qty),
            "n": n,
            "max_n": max_n,
            "min_qty": str(min_qty),
            "min_notional": str(min_notional),
        },
    )


def resolve_standard(
    parent: ParentOrder, slice_: Slice, snapshot: Snapshot, *, planned_count: int
) -> Decision:
    """``LIMIT@limit_price IOC`` with a parent cap, else ``MARKET/DAY``; notional checked.

    ``planned_count`` is the caller's plan length (one for ``market`` and ``limit``), so a
    one-shot parent never asks ``grid`` for a slice interval it does not have.
    """
    constraints = snapshot.constraints
    if parent.limit_price is not None:
        child = Child(
            index=slice_.index,
            qty=slice_.qty,
            price=parent.limit_price,
            order_type=OrderType.LIMIT,
            tif=TimeInForce.IOC,
        )
    else:
        child = Child(
            index=slice_.index,
            qty=slice_.qty,
            price=None,
            order_type=OrderType.MARKET,
            tif=TimeInForce.DAY,
        )
    reference = snapshot.reference_price
    if reference is None and parent.limit_price is None:
        # A MARKET child needs a value for the cap and min_notional check; a number the caller
        # types is not a valuation, and the service must not fall back to a position mark.
        error = ExecutionParam(
            f"the MARKET order for {parent.symbol} cannot be valued: the snapshot has no "
            "reference price (no usable touch and no closed bar before the reading).",
            details={"field": "reference_price", "value": None},
        )
        return Refuse(error.code, str(error))
    if (
        reference is not None
        and constraints.min_notional > 0
        and slice_.qty * reference < constraints.min_notional
    ):
        max_n = largest_workable_n(
            qty=parent.qty,
            step=constraints.step_size,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            reference_price=reference,
            n=planned_count,
        )
        error = slice_too_small(
            algo=parent.algo,
            qty=slice_.qty,
            n=planned_count,
            max_n=max_n,
            min_qty=constraints.min_qty,
            min_notional=constraints.min_notional,
            symbol=parent.symbol,
        )
        return Refuse(error.code, str(error))
    return Send(child)
