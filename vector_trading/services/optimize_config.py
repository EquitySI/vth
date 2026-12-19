"""``OptimizeConfig``: the settings of one grid search (Spec 03 section 7, Spec 12 section 4).

A frozen record of what ``run_optimization`` reads from a request besides the alpha, the data, the
profile and the backtest and risk settings. ``to_dict()`` is JSON-safe, in the order of the
fields, and is the part of the request the Python API sends; ``from_dict()`` reads it back and
refuses a key it does not know. The values are checked where they are used, by the runner, so the
rules exist once. The constraint here is the text form; a callable one is given to ``optimize()``
and never stored.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from types import MappingProxyType
from typing import Any

from vector_trading.errors import ConfigError


def _frozen(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): _frozen(v) for k, v in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_frozen(v) for v in value)
    return value


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    return value


@dataclass(frozen=True)
class OptimizeConfig:
    """``grid`` maps each parameter to its values (Spec 12 section 2.1); the other fields have the
    defaults of ``optimize()``."""

    grid: Mapping[str, Any] = field(hash=False)
    constraint: str | None = None
    objective: str = "sharpe_ratio"
    min_trades: int = 10
    test_frac: float = 0.3
    test_start: str | None = None
    no_split: bool = False
    max_combos: int = 5000
    top_k_artifacts: int = 5
    walk_forward: Mapping[str, Any] | None = field(default=None, hash=False)

    def __post_init__(self) -> None:
        if not isinstance(self.grid, Mapping):
            raise ConfigError(
                f"grid must map parameter names to values, got {type(self.grid).__name__}."
            )
        if self.constraint is not None and not isinstance(self.constraint, str):
            raise ConfigError(
                "the constraint of an OptimizeConfig is an expression in text, such as "
                "'fast < slow'. Give a callable to optimize(constraint=...) instead."
            )
        if self.walk_forward is not None and not isinstance(self.walk_forward, Mapping):
            raise ConfigError(
                "walk_forward must be a mapping of mode, window_bars, step_bars and embargo_bars."
            )
        object.__setattr__(self, "grid", _frozen(self.grid))
        if self.walk_forward is not None:
            object.__setattr__(self, "walk_forward", _frozen(self.walk_forward))

    def to_dict(self) -> dict[str, Any]:
        return {item.name: _plain(getattr(self, item.name)) for item in fields(self)}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> OptimizeConfig:
        known = [item.name for item in fields(cls)]
        unknown = sorted(str(key) for key in data if key not in known)
        if unknown:
            raise ConfigError(
                f"OptimizeConfig has no key {', '.join(unknown)}. Its keys are: {', '.join(known)}."
            )
        if "grid" not in data:
            raise ConfigError("OptimizeConfig needs grid, a mapping of parameters to values.")
        return cls(**dict(data))


#: The defaults of every field but ``grid``.
DEFAULTS: dict[str, Any] = {
    item.name: item.default for item in fields(OptimizeConfig) if item.name != "grid"
}
