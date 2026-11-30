"""Blending registered alphas into one (Spec 10 section 7).

``combine_alphas({"a": 0.4, "b": 0.6})`` returns ``alpha(df)``: each component runs on the same
``df``, is scaled per datetime to gross 1.0 (``ta.cs_scale``) when ``normalize`` is on, is
multiplied by its weight, and the parts are summed. A component's null weight counts as 0.0 in
the sum. Every call loads each component again from its source (:func:`registry.fresh`), so no
value one evaluation keeps in a component's module reaches the next one.

:func:`combined_spec` is the same blend as an :class:`AlphaSpec` for the services
(``backtest --combine``): its components must be loaded from their files with the import check
on.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Mapping
from typing import Any

from vector_trading import ta
from vector_trading.errors import AlphaImportError, ConfigError
from vector_trading.host import registry
from vector_trading.host.evaluate import evaluate

#: The text of ``--combine``: ``name=weight`` pairs separated by commas.
SYNTAX = "name=weight pairs separated by commas, for example a=0.4,b=0.6"


def _weight(name: Any, value: Any) -> float:
    if not isinstance(name, str) or not registry.NAME_RE.match(name):
        raise ConfigError(
            f"combine: {name!r} is not an alpha name. Name registered alphas only: lower-case "
            "letters, digits and underscores, starting with a letter."
        )
    number = isinstance(value, int | float) and not isinstance(value, bool)
    if not number or not math.isfinite(value):
        raise ConfigError(
            f"combine: the weight of '{name}' must be a finite number, got {value!r}."
        )
    return float(value)


def weights_of(weights: Mapping[str, Any]) -> dict[str, float]:
    """``weights`` checked: at least one alpha name, each with a finite number, by name."""
    if not isinstance(weights, Mapping) or not weights:
        raise ConfigError(f"combine needs at least one alpha and its weight: {SYNTAX}.")
    return {name: _weight(name, weights[name]) for name in sorted(weights)}


def parse_combine(text: str) -> dict[str, float]:
    """The weights of ``--combine`` text such as ``"a=0.4,b=0.6"``."""
    out: dict[str, float] = {}
    for part in text.split(","):
        name, sep, raw = part.partition("=")
        name = name.strip()
        if not sep or not name:
            raise ConfigError(f"--combine: {part.strip()!r} is not name=weight. Give {SYNTAX}.")
        if name in out:
            raise ConfigError(f"--combine: '{name}' is given twice.")
        try:
            value = float(raw.strip())
        except ValueError:
            raise ConfigError(
                f"--combine: the weight of '{name}' must be a number, got {raw.strip()!r}."
            ) from None
        out[name] = value
    return weights_of(out)


def label(weights: Mapping[str, float]) -> str:
    """The name a run of the blend is stored under, such as ``combo(a=0.4,b=0.6)``
    (``docs/cli/02_run_commands.md``)."""
    pairs = ",".join(f"{name}={weights[name]!r}" for name in sorted(weights))
    return f"combo({pairs})"


def _blend(names: dict[str, float], normalize: bool) -> Callable[[Any], Any]:
    def combined(df: Any) -> Any:
        total: Any = None
        for name, weight in names.items():
            spec = registry.fresh(registry.get_alpha(name))
            out = evaluate(spec, df)
            if normalize:
                out = ta.cs_scale(out)
            part = (out * weight).fillna(0.0)
            total = part if total is None else total + part
        return total

    return combined


def combine_alphas(weights: Mapping[str, float], normalize: bool = True) -> Callable[[Any], Any]:
    """``alpha(df)`` blending the registered alphas ``weights`` names (Spec 10 section 7).
    Each component runs with its default parameters. An unknown name raises
    ``AlphaNotFoundError`` here and when the blend runs."""
    names = weights_of(weights)
    for name in names:
        registry.get_alpha(name)
    return _blend(names, normalize)


def _checked(name: str) -> registry.AlphaSpec:
    spec = registry.get_alpha(name)
    if spec._source is None or spec._unsafe:
        how = "without the import check" if spec._unsafe else "by an import, not from its file"
        raise AlphaImportError(
            f"combine: alpha '{name}' was loaded {how}. A blend runs only alphas loaded from "
            "their files with the import check on."
        )
    return spec


def combined_spec(weights: Mapping[str, float], normalize: bool = True) -> registry.AlphaSpec:
    """The blend as an :class:`AlphaSpec` without parameters. Every component must be loaded
    from its file with the import check on; ``source_hash`` covers the components' sources, the
    weights and ``normalize``, and the declared lookback is the largest one when every component
    declares one."""
    names = weights_of(weights)
    specs = [_checked(name) for name in names]
    parts = [f"{s.name}:{s.source_hash}:{names[s.name]!r}" for s in specs]
    digest = hashlib.sha256(";".join([*parts, f"normalize={normalize}"]).encode("utf-8"))
    lookbacks = [s.lookback for s in specs]
    declared = None if None in lookbacks else max(lb for lb in lookbacks if lb is not None)
    spec = registry.AlphaSpec(
        name=label(names),
        description="Blend of " + ", ".join(f"{n} ({w!r})" for n, w in names.items()),
        fn=_blend(names, normalize),
        params=[],
        source_hash=digest.hexdigest()[:16],
        lookback=declared,
    )
    spec._blend = {"weights": names, "normalize": normalize}
    return spec
