"""The combine methods a fit can use (``strategies methods``): the three built-ins of Spec 40
section 4.1 and the parameters they share, as the form of the builder reads them.

The defaults are the fit request's own (``request.DEFAULTS``) and the ranges those that
``request.normalise`` checks, so a value the form accepts is a value the fit accepts. A method
written as code is only checked (``strategies method-check``), never run: no code method and no
method plugin can be chosen yet.
"""

from __future__ import annotations

from typing import Any

from vector_trading.services.strategies.request import DEFAULTS

_WEIGHTS = DEFAULTS["weights"]

#: The three built-ins, in the order of ``request.METHODS``.
BUILTINS: tuple[dict[str, str], ...] = (
    {
        "id": "equal",
        "name": "Equal weight",
        "summary": "1 / n each. Ignores how much each member moves.",
        "needs": "Needs nothing but the members.",
    },
    {
        "id": "inverse_vol",
        "name": "Inverse volatility",
        "summary": "Less to a member that moves more. Ignores correlation.",
        "needs": "Needs each member's daily volatility over the training days.",
    },
    {
        "id": "risk_parity",
        "name": "Risk parity",
        "summary": (
            "The same share of risk each. Falls back to inverse volatility when it cannot be "
            "computed."
        ),
        "needs": "Needs the members' covariance over the training days.",
    },
)

#: The parameters every built-in shares (``weights.cap``, ``.floor`` and ``.max_change``), in
#: the shape of the design's ``MethodParamSchema``. The floor must also stay below the cap.
PARAMS: tuple[dict[str, Any], ...] = (
    {
        "name": "cap",
        "label": "Cap per member",
        "type": "float",
        "default": _WEIGHTS["cap"],
        "choices": None,
        "min": 0.0,
        "minExclusive": True,
        "max": 1.0,
        "step": 0.05,
        "help": "The most one member may hold",
    },
    {
        "name": "floor",
        "label": "Floor per member",
        "type": "float",
        "default": _WEIGHTS["floor"],
        "choices": None,
        "min": 0.0,
        "minExclusive": False,
        "max": 0.2,
        "step": 0.01,
        "help": "The least a kept member holds; never above the cap",
    },
    {
        "name": "max_change",
        "label": "Change cap",
        "type": "float",
        "default": _WEIGHTS["max_change"],
        "choices": None,
        "min": 0.0,
        "minExclusive": True,
        "max": 1.0,
        "step": 0.05,
        "help": "How far a weight moves between folds; 1.0 turns it off",
    },
)

#: The sources of a method, and why the two that are drawn cannot be chosen.
SOURCES: tuple[dict[str, Any], ...] = (
    {"id": "builtin", "available": True, "reason": None},
    {
        "id": "plugin",
        "available": False,
        "reason": "No method plugin exists: there is no discovery and no parameter schema yet.",
    },
    {
        "id": "code",
        "available": False,
        "reason": (
            "Check only (strategies method-check): a method written as code is never run, "
            "since its sandbox and decision D-124 are not decided."
        ),
    },
)


def listing() -> dict[str, Any]:
    """``vt.strategies.methods.v1``: the built-ins with their parameters, and the sources."""
    return {
        "default": _WEIGHTS["method"],
        "items": [
            {**method, "source": "builtin", "params": [dict(p) for p in PARAMS]}
            for method in BUILTINS
        ],
        "sources": [dict(s) for s in SOURCES],
        "rules": ["floor < cap"],
    }
