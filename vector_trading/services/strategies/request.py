"""The fit request of Spec 40 section 11.2 with the defaults and ranges of section 12."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from vector_trading.services.strategies.errors import invalid

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
MAX_CANDIDATES = 40
#: The columns of the ``contributions`` and ``members`` series, so no candidate takes them.
RESERVED = frozenset({"datetime", "residual"})
METHODS = ("equal", "inverse_vol", "risk_parity")
MODES = ("rolling", "expanding")
KEYS = (
    "dataset",
    "profile",
    "start",
    "end",
    "candidates",
    "correlation",
    "weights",
    "walk_forward",
    "holdout_months",
    "warn",
    "backtest",
    "risk",
)
DEFAULTS: dict[str, dict[str, Any]] = {
    "correlation": {"threshold": 0.7, "window_days": 252, "min_days": 120, "unstable_gap": 0.2},
    "weights": {"method": "equal", "cap": 0.2, "floor": 0.01, "max_change": 0.1},
    "walk_forward": {"mode": "rolling", "window_days": 252, "step_days": 63, "embargo_days": 0},
    "warn": {"oos_ratio": 0.5, "min_years": 2.0, "unstable_share": 0.5, "risk_share": 0.5},
}
HOLDOUT_MONTHS = 6

Problems = list[tuple[str, str]]


def normalise(raw: Mapping[str, Any]) -> dict[str, Any]:
    """``raw`` with every default filled in, or ``StrategyInvalid`` with every problem."""
    problems: Problems = []
    for key in sorted(set(raw) - set(KEYS)):
        problems.append((str(key), "is not a key of a fit request."))

    out: dict[str, Any] = {
        "dataset": _text(raw, "dataset", problems),
        "profile": _text(raw, "profile", problems),
        "start": _day(raw, "start", problems),
        "end": _day(raw, "end", problems),
        "candidates": _candidates(raw.get("candidates"), problems),
    }
    for section in ("correlation", "weights", "walk_forward"):
        out[section] = _section(raw, section, problems)
    out["holdout_months"] = raw.get("holdout_months", HOLDOUT_MONTHS)
    out["warn"] = _section(raw, "warn", problems)
    out["backtest"] = _mapping(raw, "backtest", problems)
    out["risk"] = _mapping(raw, "risk", problems)

    for key in ("start", "end"):
        if key in out["backtest"]:
            problems.append((f"backtest.{key}", f"the period is the request's '{key}'."))
    if out["start"] and out["end"] and out["start"] > out["end"]:
        problems.append(("start", f"{out['start']} is after the end {out['end']}."))

    if not problems:
        _ranges(out, problems)
    if problems:
        raise invalid(problems)
    return out


def _text(raw: Mapping[str, Any], key: str, problems: Problems) -> str:
    value = raw.get(key)
    if isinstance(value, str) and value:
        return value
    problems.append((key, "is required."))
    return ""


def _day(raw: Mapping[str, Any], key: str, problems: Problems) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    # YAML reads 2021-01-01 as a date; a datetime is not a day.
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        problems.append((key, f"'{value}' is not a day. Write it as YYYY-MM-DD."))
        return None


def _mapping(raw: Mapping[str, Any], key: str, problems: Problems) -> dict[str, Any]:
    value = raw.get(key)
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    problems.append((key, "must be a mapping."))
    return {}


def _candidates(value: Any, problems: Problems) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CANDIDATES:
        problems.append(("candidates", f"give 1 to {MAX_CANDIDATES} candidates."))
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        field = f"candidates[{index}]"
        if not isinstance(item, Mapping) or not isinstance(item.get("alpha"), str):
            problems.append((field, "must be a mapping with an 'alpha' name."))
            continue
        name = item["alpha"]
        params = item.get("params") or {}
        for key in sorted(set(item) - {"alpha", "params"}):
            problems.append((f"{field}.{key}", "is not a key of a candidate."))
        if not isinstance(params, Mapping):
            problems.append((f"{field}.params", "must be a mapping."))
            params = {}
        if name in seen:
            problems.append((f"{field}.alpha", f"'{name}' appears twice."))
        if name in RESERVED:
            problems.append((f"{field}.alpha", f"'{name}' is a column of the fit's series."))
        seen.add(name)
        out.append({"alpha": name, "params": dict(params)})
    return out


def _section(raw: Mapping[str, Any], section: str, problems: Problems) -> dict[str, Any]:
    given = _mapping(raw, section, problems)
    defaults = DEFAULTS[section]
    for key in sorted(set(given) - set(defaults)):
        problems.append((f"{section}.{key}", "is not a setting."))
    out = {}
    for key, default in defaults.items():
        value = given.get(key, default)
        field = f"{section}.{key}"
        if isinstance(default, str):
            allowed = METHODS if key == "method" else MODES
            if value not in allowed:
                problems.append((field, f"must be one of {', '.join(allowed)}."))
        elif not _is_number(value, whole=isinstance(default, int)):
            kind = "a whole number" if isinstance(default, int) else "a number"
            problems.append((field, f"must be {kind}."))
        elif isinstance(default, float):
            value = float(value)
        out[key] = value
    return out


def _is_number(value: Any, whole: bool) -> bool:
    if isinstance(value, bool):
        return False
    if whole:
        return isinstance(value, int)
    return isinstance(value, int | float) and math.isfinite(value)


def _ranges(out: dict[str, Any], problems: Problems) -> None:
    corr, weights = out["correlation"], out["weights"]
    walk, warn = out["walk_forward"], out["warn"]
    window = corr["window_days"]
    months = out["holdout_months"]

    def within(field: str, value: float, low: float, high: float) -> None:
        if not low <= value <= high:
            problems.append((field, f"{value} is outside {low} to {high}."))

    def above(field: str, value: float, high: float) -> None:
        if not 0 < value <= high:
            problems.append((field, f"{value} is not above 0 and at most {high}."))

    within("correlation.threshold", corr["threshold"], 0.3, 0.99)
    within("correlation.window_days", window, 60, 2520)
    within("correlation.min_days", corr["min_days"], 20, window)
    within("correlation.unstable_gap", corr["unstable_gap"], 0.05, 1.0)
    above("weights.cap", weights["cap"], 1.0)
    within("weights.floor", weights["floor"], 0.0, 0.2)
    if weights["floor"] >= weights["cap"]:
        problems.append(("weights.floor", "must be below the cap."))
    above("weights.max_change", weights["max_change"], 1.0)
    if walk["window_days"] < corr["min_days"]:
        problems.append(
            ("walk_forward.window_days", f"must be at least min_days ({corr['min_days']}).")
        )
    if walk["step_days"] < 10:
        problems.append(("walk_forward.step_days", "must be at least 10."))
    if walk["embargo_days"] < 0:
        problems.append(("walk_forward.embargo_days", "must be at least 0."))
    if not _is_number(months, whole=True) or not 0 <= months <= 12:
        problems.append(("holdout_months", "must be a whole number from 0 to 12."))
    for key in ("oos_ratio", "unstable_share", "risk_share"):
        within(f"warn.{key}", warn[key], 0.0, 1.0)
    within("warn.min_years", warn["min_years"], 0.0, 20.0)
