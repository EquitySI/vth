"""Rounding, plan hashing and plan validation (Spec 35 sections 7 and 8).

Every rule here is deterministic and pure: ``floor_to_step`` on ``step_size``, the remainder on
the last slice, and a SHA-256 over the canonical parent plus slices. The journal stores exactly
this document, so a rerun can prove it reuses the same plan.
"""

from __future__ import annotations

import hashlib
import json
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.models import ParentOrder, Slice, iso_z

__all__ = [
    "canonical_parent",
    "ceil_to_step",
    "content_hash",
    "floor_to_step",
    "largest_workable_n",
    "quantize_tick",
    "validate_plan",
]


def floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    """``value`` floored onto ``step``; the one quantity rounding of Spec 35 section 8."""
    if not isinstance(value, Decimal) or not isinstance(step, Decimal):
        raise TypeError("floor_to_step takes Decimals; a float is never accepted.")
    if step <= 0:
        raise ValueError(f"step must be > 0, got {step}.")
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


def ceil_to_step(value: Decimal, step: Decimal) -> Decimal:
    """``value`` rounded up onto ``step``."""
    if not isinstance(value, Decimal) or not isinstance(step, Decimal):
        raise TypeError("ceil_to_step takes Decimals; a float is never accepted.")
    if step <= 0:
        raise ValueError(f"step must be > 0, got {step}.")
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def quantize_tick(value: Decimal, tick: Decimal) -> Decimal:
    """``value`` rounded onto ``tick`` with ``ROUND_HALF_UP`` (the touch mid of section 9)."""
    if not isinstance(value, Decimal) or not isinstance(tick, Decimal):
        raise TypeError("quantize_tick takes Decimals; a float is never accepted.")
    if tick <= 0:
        raise ValueError(f"tick must be > 0, got {tick}.")
    return (value / tick).to_integral_value(rounding=ROUND_HALF_UP) * tick


def _steps_to(value: Decimal, step: Decimal) -> int:
    """The least whole number of ``step`` that is at least ``value``. The remainder decides, so
    nothing is rounded."""
    whole, rest = divmod(value, step)
    return int(whole) if rest == 0 else int(whole) + 1


def largest_workable_n(
    *,
    qty: Decimal,
    step: Decimal,
    min_qty: Decimal,
    min_notional: Decimal,
    reference_price: Decimal | None,
    n: int,
) -> int:
    """The largest grid count up to ``n`` whose floor-to-step slice clears the minimums.

    The smallest slice that clears them is a whole number of steps, and never fewer than one: a
    slice of 0 is no order. As many counts work as that slice fits into ``qty``. Zero means none.
    """
    if step <= 0:
        raise ValueError(f"step must be > 0, got {step}.")
    lots = max(1, _steps_to(min_qty, step))
    if min_notional > 0 and reference_price is not None:
        lots = max(lots, _steps_to(min_notional, step * reference_price))
    return max(0, min(n, int(qty // (lots * step))))


def canonical_parent(parent: ParentOrder) -> dict[str, Any]:
    """The parent without ``parent_id``, in the canonical form of Spec 35 section 7."""
    return {
        "account": parent.account,
        "symbol": parent.symbol,
        "side": parent.side.value,
        "qty": str(parent.qty),
        "limit_price": None if parent.limit_price is None else str(parent.limit_price),
        "window": parent.window.to_dict(),
        "algo": parent.algo,
        "options": dict(parent.options),
    }


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(parent: ParentOrder, slices: tuple[Slice, ...]) -> str:
    """SHA-256 of the canonical plan (parent fields and slices, never the row's ``at``)."""
    payload = {
        "parent": canonical_parent(parent),
        "slices": [item.to_dict() for item in slices],
    }
    return hashlib.sha256(_dumps(payload).encode("utf-8")).hexdigest()


def validate_plan(parent: ParentOrder, slices: tuple[Slice, ...], algo: str) -> None:
    """Refuse a plan whose quantities or due times do not describe the parent exactly."""
    if not slices:
        raise ExecutionParam(
            f"algorithm '{algo}' planned no slice.", details={"algo": algo, "field": "plan"}
        )
    total = sum((item.qty for item in slices), Decimal("0"))
    if total != parent.qty:
        raise ExecutionParam(
            f"algorithm '{algo}' planned {total} over {len(slices)} slices, not the parent's "
            f"{parent.qty}.",
            details={"algo": algo, "field": "plan", "value": str(total), "qty": str(parent.qty)},
        )
    for expected, item in enumerate(slices):
        if item.index != expected:
            raise ExecutionParam(
                f"algorithm '{algo}' planned slice index {item.index} at position {expected}.",
                details={"algo": algo, "field": "plan", "value": str(item.index)},
            )
        if not parent.window.start <= item.due_at < parent.window.end:
            raise ExecutionParam(
                f"algorithm '{algo}' planned slice {item.index} at {iso_z(item.due_at)}, "
                f"outside the window {iso_z(parent.window.start)}..{iso_z(parent.window.end)}.",
                details={"algo": algo, "field": "plan", "value": iso_z(item.due_at)},
            )
        if item.qty <= 0:
            raise ExecutionParam(
                f"algorithm '{algo}' planned a non-positive slice {item.index}.",
                details={"algo": algo, "field": "qty", "value": str(item.qty)},
            )
