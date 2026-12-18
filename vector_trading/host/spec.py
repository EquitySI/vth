"""What an alpha declares about its run, beside its parameters: ``ranges``, ``targets`` and
``legs`` of ``@register_alpha`` (the run-setup SPEC, ``alphas setup``).

``ranges`` gives a numeric parameter its bounds, its step and the range its grid starts with:
``{"lookback": {"min": 5, "max": 120, "step": 5, "grid": [20, 55]}}``; ``"grid": True`` is the
whole range. ``targets`` are what the alpha trades: ``{"venue", "kind" ("spot" or "perp"),
"symbol"}`` with an optional ``id``, ``data_symbol`` (the symbol whose data it reads, when that
differs: declaring it is what allows the difference), ``fills_at`` and ``profile``. ``legs`` are
the one or two legs of a book (``crates/vt-core/src/book/check.rs`` ``MAX_LEGS``), daily bars
only: ``{"target", "side", "profile"}`` with an optional ``id``, ``weight``, ``leverage``,
``funding`` (a funding dataset) and ``dataset``.

The checks here are the same at registration and when the declaration is read from the source
without running it (:func:`declared_in`), so both give the same SPEC.
"""

from __future__ import annotations

import ast
import math
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.host.registry import ParamSpec

#: The most legs a book has (``MAX_LEGS`` of the core's book check).
MAX_LEGS = 2
#: The bar of a leg: a book runs daily bars in this version.
LEG_BAR = "1d"
TARGET_KINDS = ("spot", "perp")
SIDES = ("long", "short")
RANGE_KEYS = ("min", "max", "step", "grid")
TARGET_KEYS = ("id", "venue", "kind", "symbol", "data_symbol", "fills_at", "profile")
LEG_KEYS = ("id", "target", "side", "profile", "weight", "leverage", "funding", "dataset", "bar")
#: The keywords of ``@register_alpha`` a static read takes, besides ``name`` and ``description``.
DECLARED = ("data", "lookback", "tags", "ranges", "targets", "legs")
_WEIGHT_TOLERANCE = 1e-9


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ConfigError(f"{what} must be a finite number, got {value!r}.")
    return value


def _text(value: Any, what: str, *, required: bool = True) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{what} must be non-empty text, got {value!r}.")
    return value.strip()


def _mapping(value: Any, what: str, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{what} must be a dict with {', '.join(keys)}.")
    unknown = sorted(str(k) for k in value if k not in keys)
    if unknown:
        raise ConfigError(
            f"{what} has unknown key(s) {', '.join(unknown)}. Use: {', '.join(keys)}."
        )
    return value


def check_ranges(ranges: Any) -> dict[str, dict[str, Any]]:
    """``ranges`` in full (``min``, ``max``, ``step``, ``grid``), checked on its own."""
    if not isinstance(ranges, dict):
        raise ConfigError('ranges= must be a dict such as {"lookback": {"min": 5, "max": 120}}.')
    out: dict[str, dict[str, Any]] = {}
    for name, raw in ranges.items():
        what = f"ranges['{name}']"
        body = _mapping(raw, what, RANGE_KEYS)
        low = _number(body.get("min"), f"{what}['min']")
        high = _number(body.get("max"), f"{what}['max']")
        if low > high:
            raise ConfigError(f"{what}: min {low} is above max {high}.")
        step = body.get("step")
        if step is not None and _number(step, f"{what}['step']") <= 0:
            raise ConfigError(f"{what}['step'] must be above 0, got {step}.")
        grid = body.get("grid")
        if grid is True:
            grid = (low, high)
        elif grid is not None and grid is not False:
            if not isinstance(grid, list | tuple) or len(grid) != 2:
                raise ConfigError(f"{what}['grid'] must be True or [from, to].")
            grid = (_number(grid[0], f"{what}['grid']"), _number(grid[1], f"{what}['grid']"))
            if grid[0] > grid[1] or grid[0] < low or grid[1] > high:
                raise ConfigError(
                    f"{what}['grid'] runs {grid[0]} to {grid[1]}; it must lie inside "
                    f"{low} to {high}, the start not above the end."
                )
        out[str(name)] = {"min": low, "max": high, "step": step, "grid": grid or None}
    return out


def apply_ranges(params: list[ParamSpec], ranges: dict[str, dict[str, Any]]) -> list[ParamSpec]:
    """``params`` with their declared bounds; a range of a parameter that is not a number, or
    a default outside its own bounds, is refused."""
    by_name = {p.name: p for p in params}
    unknown = sorted(set(ranges) - set(by_name))
    if unknown:
        raise ConfigError(
            f"ranges= names {', '.join(unknown)}, which is not a parameter. "
            f"Parameters: {', '.join(by_name) or 'none'}."
        )
    out = []
    for param in params:
        bounds = ranges.get(param.name)
        if bounds is None:
            out.append(param)
            continue
        if param.type not in ("int", "float"):
            raise ConfigError(f"ranges['{param.name}']: only an int or float parameter has bounds.")
        whole = [bounds["min"], bounds["max"], bounds["step"] or 1, *(bounds["grid"] or ())]
        if param.type == "int" and any(float(v) != int(v) for v in whole):
            raise ConfigError(f"ranges['{param.name}']: an int parameter takes whole numbers.")
        if not bounds["min"] <= param.default <= bounds["max"]:
            raise ConfigError(
                f"parameter '{param.name}' defaults to {param.default}, outside its range "
                f"{bounds['min']} to {bounds['max']}."
            )
        grid = bounds["grid"]
        out.append(
            replace(
                param,
                min=bounds["min"],
                max=bounds["max"],
                step=bounds["step"],
                grid=(grid[0], grid[1]) if grid else None,
            )
        )
    return out


def bounds(param: ParamSpec) -> dict[str, Any]:
    """The declared bounds of ``param`` as JSON: ``min``, ``max``, ``step`` and ``grid``."""
    return {
        "min": param.min,
        "max": param.max,
        "step": param.step,
        "grid": list(param.grid) if param.grid else None,
    }


def check_targets(targets: Any) -> tuple[dict[str, Any], ...]:
    """The targets in full, each with its ``id`` (``t1``, ``t2``, ... when none is given)."""
    if not isinstance(targets, list | tuple):
        raise ConfigError("targets= must be a list of dicts with venue, kind and symbol.")
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(targets):
        what = f"targets[{index}]"
        body = _mapping(raw, what, TARGET_KEYS)
        kind = body.get("kind", "spot")
        if kind not in TARGET_KINDS:
            raise ConfigError(f"{what}['kind'] must be one of {', '.join(TARGET_KINDS)}.")
        out.append(
            {
                "id": _text(body.get("id", f"t{index + 1}"), f"{what}['id']"),
                "venue": str(_text(body.get("venue"), f"{what}['venue']")).lower(),
                "kind": kind,
                "symbol": _text(body.get("symbol"), f"{what}['symbol']"),
                "data_symbol": _text(
                    body.get("data_symbol"), f"{what}['data_symbol']", required=False
                ),
                "fills_at": _text(body.get("fills_at"), f"{what}['fills_at']", required=False),
                "profile": _text(body.get("profile"), f"{what}['profile']", required=False),
            }
        )
    ids = [t["id"] for t in out]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise ConfigError(f"targets= has the id {twice[0]} twice.")
    return tuple(out)


def check_legs(legs: Any, targets: tuple[dict[str, Any], ...]) -> tuple[dict[str, Any], ...]:
    """The legs in full: at most two, on daily bars, each on a declared target, the weights
    adding up to 1."""
    if not isinstance(legs, list | tuple):
        raise ConfigError("legs= must be a list of dicts with target, side and profile.")
    if len(legs) > MAX_LEGS:
        raise ConfigError(f"legs= has {len(legs)} legs; a book has at most {MAX_LEGS}.")
    known = {t["id"] for t in targets}
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(legs):
        what = f"legs[{index}]"
        body = _mapping(raw, what, LEG_KEYS)
        target = _text(body.get("target"), f"{what}['target']")
        if target not in known:
            raise ConfigError(f"{what}['target'] {target} is not the id of a declared target.")
        side = body.get("side", "long")
        if side not in SIDES:
            raise ConfigError(f"{what}['side'] must be long or short.")
        if body.get("bar", LEG_BAR) != LEG_BAR:
            raise ConfigError(f"{what}: a leg runs on {LEG_BAR} bars in this version.")
        weight = _number(body.get("weight", 1.0 / len(legs)), f"{what}['weight']")
        leverage = _number(body.get("leverage", 1.0), f"{what}['leverage']")
        if weight <= 0 or leverage <= 0:
            raise ConfigError(f"{what}: weight and leverage must be above 0.")
        out.append(
            {
                "id": _text(body.get("id", f"leg{index + 1}"), f"{what}['id']"),
                "target": target,
                "side": side,
                "profile": _text(body.get("profile"), f"{what}['profile']"),
                "weight": float(weight),
                "leverage": float(leverage),
                "funding": _text(body.get("funding"), f"{what}['funding']", required=False),
                "dataset": _text(body.get("dataset"), f"{what}['dataset']", required=False),
                "bar": LEG_BAR,
            }
        )
    if out and abs(sum(leg["weight"] for leg in out) - 1.0) > _WEIGHT_TOLERANCE:
        raise ConfigError("legs= weights must add up to 1.")
    return tuple(out)


# ---- the static read ----------------------------------------------------------------------------


def _literal(node: ast.expr, what: str) -> Any:
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        raise ConfigError(
            f"{what} is not written as a literal, so it cannot be read without running the "
            "alpha. Write the value itself (numbers, text, lists and dicts)."
        ) from None


def _annotation(node: ast.expr | None) -> Any:
    """The annotation as ``_param_type`` reads it: a type name, or ``("Literal", choices)``."""
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript):
        base = node.value
        named = base.id if isinstance(base, ast.Name) else getattr(base, "attr", None)
        if named == "Literal":
            choices = _literal(node.slice, "a Literal annotation")
            return ("Literal", choices if isinstance(choices, tuple) else (choices,))
    return ast.unparse(node)


def _static_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ParamSpec]:
    from vector_trading.host.registry import ParamSpec, _param_type

    positional = [*fn.args.posonlyargs, *fn.args.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(fn.args.defaults))
    pairs = list(zip(positional, [*defaults, *fn.args.defaults], strict=True))
    pairs += list(zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True))
    if not pairs:
        raise ConfigError(f"alpha '{fn.name}' must take the DataFrame as its first parameter.")
    out = []
    for arg, default in pairs[1:]:
        if default is None:
            raise ConfigError(f"alpha parameter '{arg.arg}' has no default.")
        value = _literal(default, f"the default of '{arg.arg}'")
        hint = _annotation(arg.annotation)
        if isinstance(hint, tuple):
            out.append(ParamSpec(arg.arg, "choice", value, hint[1]))
            continue
        known = {"int": int, "float": float, "bool": bool, "str": str}.get(hint or "", hint)
        kind, choices = _param_type(known, value)
        out.append(ParamSpec(arg.arg, kind, value, choices))
    return out


def declared_in(fn: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call) -> dict[str, Any]:
    """The declaration of the alpha whose function is ``fn`` and whose ``@register_alpha`` is
    ``call``, read from the source without running it: ``name``, ``description``, ``params``
    (``ParamSpec`` with the declared bounds) and the keywords of :data:`DECLARED`. The checks
    are those of ``register_alpha``."""
    from vector_trading.host import recipe as recipe_mod
    from vector_trading.host import registry

    given = {k.arg: k.value for k in call.keywords if k.arg is not None}
    for index, key in enumerate(("name", "description")):
        if index < len(call.args):
            given[key] = call.args[index]
    found = {
        k: _literal(v, f"{k}=") for k, v in given.items() if k in (*DECLARED, "name", "description")
    }
    params = _static_params(fn)
    ranges = check_ranges(found["ranges"]) if found.get("ranges") is not None else {}
    targets = check_targets(found["targets"]) if found.get("targets") is not None else ()
    legs = check_legs(found["legs"], targets) if found.get("legs") is not None else ()
    doc = (ast.get_docstring(fn) or "").split("\n")[0]
    return {
        "name": found.get("name") or fn.name,
        "description": found.get("description") or doc,
        "params": apply_ranges(params, ranges),
        "data": recipe_mod.validate(found["data"]) if found.get("data") is not None else None,
        "lookback": registry._declared_lookback(found.get("lookback")),
        "tags": registry._tags(found.get("tags", ())),
        "targets": targets,
        "legs": legs,
        "declared": bool(ranges or targets or legs),
    }
