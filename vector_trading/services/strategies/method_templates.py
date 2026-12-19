"""Combine methods written as code to start from (``strategies method-templates``).

Text only: nothing here is imported, compiled or run (a code method is check only, decision
D-124; ``strategies method-check``). Three templates, and the weighting of the three built-in
methods written out as code, before the built-ins' cap, floor and change limit. Every source
passes ``method_check.check``.
"""

from __future__ import annotations

from typing import Any

__all__ = ["TEMPLATES"]

_HEAD = """from __future__ import annotations

from vector_trading import register_method
"""

_BLANK = f"""{_HEAD}

@register_method(name="my_method", description="Say in one line how the members are weighted")
def method(returns, previous):
    members = list(returns)
    weight = 1.0 / len(members)
    return {{member: weight for member in members}}
"""

_EQUAL_FLOOR = f"""{_HEAD}

@register_method(name="equal_floor", description="Equal weight, no member below the floor")
def method(returns, previous, floor: float = 0.02, cap: float = 0.4):
    members = list(returns)
    count = len(members)
    raw = [min(cap, max(floor, 1.0 / count)) for _ in members]
    total = sum(raw)
    return {{member: share / total for member, share in zip(members, raw)}}
"""

_INVERSE_SHRUNK = """from __future__ import annotations

import math
from typing import Literal

from vector_trading import register_method


def volatility(days, basis):
    mean = sum(days) / len(days)
    if basis == "range":
        return max(days) - min(days)
    return math.sqrt(sum((day - mean) ** 2 for day in days) / len(days))


@register_method(name="inverse_vol_shrunk", description="Inverse volatility, pulled to equal")
def method(
    returns,
    previous,
    shrink: float = 0.3,
    window: int = 60,
    smooth: bool = True,
    basis: Literal["std", "range"] = "std",
):
    members = list(returns)
    count = len(members)
    vols = [volatility(returns[member][-window:], basis) for member in members]
    inverse = [1.0 / vol for vol in vols]
    total = sum(inverse)
    weights = {}
    for member, share in zip(members, inverse):
        weights[member] = (1.0 - shrink) * share / total + shrink / count
    if smooth and previous:
        for member in members:
            weights[member] = 0.5 * weights[member] + 0.5 * previous[member]
    return weights
"""

_EQUAL = f"""{_HEAD}

@register_method(name="equal", description="1 / n each, as the built-in equal weight")
def method(returns, previous):
    members = list(returns)
    weight = 1.0 / len(members)
    return {{member: weight for member in members}}
"""

_INVERSE_VOL = """from __future__ import annotations

import math

from vector_trading import register_method


@register_method(name="inverse_vol", description="Less to a member that moves more")
def method(returns, previous):
    members = list(returns)
    vols = []
    for member in members:
        days = returns[member]
        mean = sum(days) / len(days)
        vols.append(math.sqrt(sum((day - mean) ** 2 for day in days) / len(days)))
    inverse = [1.0 / vol for vol in vols]
    total = sum(inverse)
    return {member: share / total for member, share in zip(members, inverse)}
"""

_RISK_PARITY = """from __future__ import annotations

import math

from vector_trading import register_method


def covariance(left, right):
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    return sum((a - mean_left) * (b - mean_right) for a, b in zip(left, right)) / len(left)


@register_method(name="risk_parity", description="The same share of risk each")
def method(returns, previous, steps: int = 50):
    members = list(returns)
    count = len(members)
    matrix = [[covariance(returns[a], returns[b]) for b in members] for a in members]
    weights = [1.0 / count] * count
    for _ in range(steps):
        risk = [sum(matrix[i][j] * weights[j] for j in range(count)) for i in range(count)]
        scale = [math.sqrt(max(weights[i] * risk[i], 1e-18)) for i in range(count)]
        weights = [weights[i] / scale[i] for i in range(count)]
        total = sum(weights)
        weights = [weight / total for weight in weights]
    return dict(zip(members, weights))
"""


def _template(id_: str, name: str, group: str, summary: str, source: str) -> dict[str, Any]:
    return {"id": id_, "name": name, "group": group, "summary": summary, "source": source}


#: The templates, then the built-ins as code (``group`` ``templates`` or ``built-in``).
TEMPLATES: list[dict[str, Any]] = [
    _template(
        "blank",
        "Blank",
        "templates",
        "The function and the decorator, equal weight until you change it.",
        _BLANK,
    ),
    _template(
        "equal_floor",
        "Equal weight with floor",
        "templates",
        "1 / n, no member below the floor or above the cap.",
        _EQUAL_FLOOR,
    ),
    _template(
        "inverse_shrunk",
        "Inverse volatility, shrunk",
        "templates",
        "Inverse volatility pulled toward equal weight; four parameter types.",
        _INVERSE_SHRUNK,
    ),
    _template(
        "equal",
        "Equal weight",
        "built-in",
        "The built-in equal weight as code, before its cap, floor and change limit.",
        _EQUAL,
    ),
    _template(
        "inverse_vol",
        "Inverse volatility",
        "built-in",
        "The built-in inverse volatility as code, before its cap, floor and change limit.",
        _INVERSE_VOL,
    ),
    _template(
        "risk_parity",
        "Risk parity",
        "built-in",
        "The built-in risk parity as code, before its cap, floor and change limit.",
        _RISK_PARITY,
    ),
]
