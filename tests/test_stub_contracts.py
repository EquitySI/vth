"""Contract of the portfolio and paper skeletons: protocols have no behaviour, and every
unimplemented method raises NotImplementedError until its lane implements it."""

from __future__ import annotations

import importlib
import inspect
from typing import Any

import pytest

MODULES = [
    "vector_trading.portfolio.account",
    "vector_trading.portfolio.sim_account",
    "vector_trading.portfolio.reconciler",
    "vector_trading.portfolio.weights",
    "vector_trading.paper.broker",
    "vector_trading.paper.buffer",
    "vector_trading.paper.checks",
    "vector_trading.paper.engine",
    "vector_trading.paper.feed",
    "vector_trading.paper.feeds.binance",
    "vector_trading.paper.paper_broker",
    "vector_trading.paper.state",
]


def public_classes() -> list[tuple[str, type]]:
    found = []
    for name in MODULES:
        module = importlib.import_module(name)
        for cls_name in getattr(module, "__all__", []):
            member = getattr(module, cls_name)
            if inspect.isclass(member):
                found.append((f"{name}.{cls_name}", member))
    return found


def dummy_args(func: Any, skip_self: bool = True) -> list[object]:
    """One placeholder per required parameter."""
    params = list(inspect.signature(func).parameters.values())
    if skip_self:
        params = params[1:]
    return [
        object()
        for p in params
        if p.default is inspect.Parameter.empty and p.kind == p.POSITIONAL_OR_KEYWORD
    ]


def methods(cls: type) -> list[tuple[str, Any]]:
    return [
        (name, member)
        for name, member in vars(cls).items()
        if inspect.isfunction(member) and not name.startswith("_")
    ]


@pytest.mark.parametrize(
    ("name", "cls"), public_classes(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_skeleton_classes_follow_their_contract(name: str, cls: type) -> None:
    is_protocol = getattr(cls, "_is_protocol", False)
    if is_protocol:
        for method_name, method in methods(cls):
            assert method(None, *dummy_args(method)) is None, f"{name}.{method_name}"
        return
    init = cls.__init__
    instance = cls(*dummy_args(init)) if init is not object.__init__ else cls()
    for _method_name, method in methods(cls):
        with pytest.raises(NotImplementedError):
            method(instance, *dummy_args(method))
