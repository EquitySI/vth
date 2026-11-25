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


def largest_workable_n(
    *,
    qty: Decimal,
    step: Decimal,
    min_qty: Decimal,
    min_notional: Decimal,
    reference_price: Decimal | None,
    n: int,
) -> int:
    """The largest grid count whose floor-to-step slice still clears the minimums.

    Quantity and notional give an upper bound; a bounded downward walk handles the truncation
    of ``floor_to_step`` when ``min_qty`` is not itself on the step. Zero means none works.
    """
    limit = n
    if min_qty > 0:
        limit = min(limit, int(qty // min_qty))
    if min_notional > 0 and reference_price is not None and reference_price > 0:
        limit = min(limit, int((qty * reference_price) // min_notional))
    candidate = max(0, limit)
    for _ in range(1024):
        if candidate <= 0:
            return 0
        slice_qty = floor_to_step(qty / Decimal(candidate), step)
        notional_ok = (
            reference_price is None
            or min_notional <= 0
            or slice_qty * reference_price >= min_notional
        )
        if slice_qty >= min_qty and notional_ok:
            return candidate
        candidate -= 1
    return candidate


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
