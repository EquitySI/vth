"""The run setup of an alpha (``alphas setup``): its SPEC, read from the source without running
it, the checks of a setup and the size of its run matrix.

The SPEC is what the code declares (``host/spec.py``): parameters with their bounds, the data it
reads, what it trades, its legs, the time its data covers and its warmup (``lookback``), the
profiles a run can take, and the matrix rows. A value is changed only inside the declared
bounds; what the code does not declare is not editable. The checks are the refusals the engine
can verify before a run (``checks``); look-ahead is the prefix check every backtest of the
matrix runs (``services/check.py``). The run itself is ``services/alpha_setup_run.py``.
"""

from __future__ import annotations

import ast
import itertools
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.host import registry
from vector_trading.host import spec as spec_mod
from vector_trading.intervals import seconds as bar_seconds
from vector_trading.services import alphas as alphas_service
from vector_trading.services.settings import Settings

#: Above this many trials a run waits for ``--confirm``.
SOFT_CAP = 200
#: Above this many trials a run is refused.
HARD_CAP = 5000
#: What one trial takes, in seconds, for the estimate of a run's cost.
SECONDS_PER_TRIAL = 0.9375
#: The matrix row of an alpha that names no target: every symbol of its data, as one run.
ALL_SYMBOLS = "*"
#: The profile a backtest takes when none is named.
DEFAULT_PROFILE = "binance_spot"
OHLCV_FIELDS = ["open", "high", "low", "close", "volume"]
#: When a bar's value is stamped and when the code reads it: both at the bar's close (Spec 03
#: section 2.1), so the order of the two cannot look ahead.
STAMPED = "bar close"


# ---- the declaration --------------------------------------------------------------------------


def locate(settings: Settings, name: str) -> tuple[Path, str, dict[str, Any]]:
    """``(file, source, declaration)`` of the alpha ``name`` in the alphas directory, read with
    :func:`host.spec.declared_in`: nothing is imported or run."""
    if not registry.NAME_RE.match(name):
        raise ConfigError(
            f"alpha name '{name}' is invalid. Use lower-case letters, digits and underscores."
        )
    hits: list[tuple[Path, str, Any, Any]] = []
    folder = settings.alphas_dir
    for path in sorted(folder.glob("*.py")) if folder.is_dir() else []:
        if path.name.startswith("_"):
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            if path.stem == name:
                raise ConfigError(f"{path.name} does not parse: {exc}. Fix it first.") from exc
            continue
        hits += [
            (path, source, fn, call) for fn, call in alphas_service.register_alpha_defs(tree, name)
        ]
    if not hits:
        raise AlphaNotFoundError(f"alpha '{name}' was not found in {folder}.")
    if len(hits) > 1:
        files = ", ".join(sorted({h[0].name for h in hits}))
        raise ConfigError(f"alpha '{name}' is registered more than once ({files}). Rename one.")
    path, source, fn, call = hits[0]
    return path, source, spec_mod.declared_in(fn, call)


# ---- the data ---------------------------------------------------------------------------------


def _day(text: Any) -> str | None:
    return str(text)[:10] if text else None


def _named_dataset(settings: Settings, dataset_id: str) -> dict[str, Any]:
    from vector_trading.services import data as data_service

    try:
        info = data_service.dataset_info(settings, dataset_id)
    except Exception:
        return _dataset(dataset_id, False, [], OHLCV_FIELDS, None, None, None)
    return _dataset(
        dataset_id,
        True,
        info["symbols"],
        OHLCV_FIELDS,
        info["interval"],
        info["start"],
        info["end"],
    )


def _dataset(
    name: str,
    installed: bool,
    symbols: list[str],
    fields: list[str],
    bar: str | None,
    first: Any,
    last: Any,
) -> dict[str, Any]:
    return {
        "name": name,
        "installed": installed,
        "symbols": list(symbols),
        "fields": list(fields),
        "bar": bar,
        "stamped": STAMPED,
        "read_at": STAMPED,
        "alignment": None,
        "dropped_bars": 0,
        "first": _day(first),
        "last": _day(last),
    }


def _series(settings: Settings) -> list[dict[str, Any]]:
    from vector_trading.services import ohlcv

    try:
        series: list[dict[str, Any]] = ohlcv.catalog(settings)["series"]
    except Exception:
        series = []
    return series


def _instrument_datasets(
    settings: Settings, recipe: dict[str, Any], run_bar: str | None
) -> list[dict[str, Any]]:
    from vector_trading.services import alpha_setup_align

    series = _series(settings)
    bar = recipe.get("interval", "1d")
    out = []
    for name in recipe["instruments"]:
        held = [s for s in series if s.get("instrument") == name]
        out.append(
            _dataset(
                name,
                bool(held),
                [name],
                OHLCV_FIELDS,
                (recipe.get("read_at") or {}).get(name, bar),
                min((s["first"] for s in held), default=None),
                max((s["last"] for s in held), default=None),
            )
        )
    found = alpha_setup_align.dropped(settings, recipe, run_bar or bar, series)
    for row in out:
        row["alignment"] = "as of" if recipe.get("align_to") else None
        row.update(found.get(row["name"], {}))
    return out


def _universe_datasets(settings: Settings, universe: dict[str, Any]) -> list[dict[str, Any]]:
    from vector_trading.services import markets
    from vector_trading.services import universe as universe_service

    try:
        chosen = universe_service.resolve(settings, universe)
    except Exception:
        chosen = []
    out = []
    for market_id in universe["markets"]:
        dataset_id = markets.dataset_id(market_id, universe["bar"])
        found = _named_dataset(settings, dataset_id)
        found["symbols"] = [r["symbol"] for r in chosen if r["market"] == market_id]
        found["bar"] = universe["bar"]
        out.append(found)
    return out


def datasets_of(
    settings: Settings, declared: dict[str, Any], dataset: str | None, bar: str | None = None
) -> list[dict[str, Any]]:
    """The data a run reads: the named dataset, else the recipe's instruments or universe. The
    instruments' ``dropped_bars`` are counted at ``bar``, the recipe's own when ``None``."""
    recipe = declared["data"]
    if dataset:
        return [_named_dataset(settings, dataset)]
    if recipe is None:
        return []
    if "universe" in recipe:
        return _universe_datasets(settings, recipe["universe"])
    return _instrument_datasets(settings, recipe, bar)


# ---- the profiles and targets -----------------------------------------------------------------


def defaults() -> dict[str, Any]:
    """The settings a backtest takes when none is given."""
    return dict(_core.BacktestConfig.from_dict({}).to_dict())


def is_perp(row: dict[str, Any]) -> bool:
    """A profile of perpetual futures: its id or description says so (a profile has no field
    for the instrument type)."""
    profile = row.get("profile") or {}
    return "perp" in str(row["id"]).lower() or "perpetual" in str(profile.get("description", ""))


def profiles_of(settings: Settings, declared: dict[str, Any]) -> list[dict[str, Any]]:
    """Every profile a backtest takes (kind ``spot``, valid), those that fit a universe only.
    Funding is never modelled: ``funding_bps`` is null and ``funding`` says so, never zero."""
    from vector_trading.services import profiles as profile_service
    from vector_trading.services import universe as universe_service

    universe = universe_service.of_recipe(declared["data"])
    fitting = set(universe_service.fitting_profiles(settings, universe)) if universe else None
    config = defaults()
    out = []
    for row in profile_service.list_profiles(settings):
        if not row["valid"] or row["kind"] != "spot":
            continue
        if fitting is not None and row["id"] not in fitting:
            continue
        profile = row["profile"]
        out.append(
            {
                "name": row["id"],
                "tier": row.get("tier", "official"),
                "currency": profile.get("currency"),
                "fee_bps": profile.get("taker_fee_bps"),
                "slippage_bps": config.get("slippage_bps"),
                "leverage_cap": profile.get("max_leverage"),
                "perp": is_perp(row),
                "funding_bps": None,
                "funding": "not modelled",
                "close_rule": config.get("fill_at"),
            }
        )
    return out


def _venues() -> dict[str, dict[str, Any]]:
    from vector_trading.connectors.venues.table import venue_rows

    return {row["venue"]: row for row in venue_rows()}


def targets_of(declared: dict[str, Any], datasets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The declared targets with what a run can do with each. A venue the venue table does not
    hold is ``unsupported``; a perpetual is backtested with funding not modelled and has no live
    trading in this version."""
    venues = _venues()
    held = {s for d in datasets for s in d["symbols"]}
    only = sorted(held)[0] if len(held) == 1 else None
    out = []
    for target in declared["targets"]:
        venue = venues.get(target["venue"])
        perp = target["kind"] == "perp"
        reads = target["data_symbol"] or (target["symbol"] if target["symbol"] in held else only)
        status = "supported" if venue is not None else "unsupported"
        capability = (venue or {}).get("capabilities", {}).get("perpetual" if perp else "spot")
        out.append(
            {
                "id": target["id"],
                "venue": target["venue"],
                "kind": target["kind"],
                "symbol": target["symbol"],
                "data_symbol": reads if reads != target["symbol"] else None,
                "declared": target["data_symbol"] is not None,
                "fills_at": target["fills_at"],
                "profile": target["profile"],
                "status": status,
                "backtest": venue is not None,
                "live": venue is not None and venue["state"] == "built" and capability == "yes",
                "funding_not_modelled": perp,
            }
        )
    return out


# ---- the SPEC ---------------------------------------------------------------------------------


def first_start(data_start: str, warmup_bars: int, bar: str) -> str:
    """The first day on which every lookback has its bars: the data's first day plus the
    warmup, rounded up to whole days; a bar size vth does not name counts as a day."""
    try:
        length = bar_seconds(bar)
    except ConfigError:
        length = 86400
    days = math.ceil(warmup_bars * length / 86400)
    day = datetime.strptime(data_start, "%Y-%m-%d").replace(tzinfo=UTC) + timedelta(days=days)
    return day.strftime("%Y-%m-%d")


def _time(
    settings: Settings, declared: dict[str, Any], datasets: list[dict[str, Any]], named: bool
) -> dict[str, Any]:
    from vector_trading.services import alpha_setup_align

    recipe = declared["data"] or {}
    instruments = not named and "instruments" in recipe
    bar = (recipe.get("interval") or "1d") if instruments else None
    bar = bar or next((d["bar"] for d in datasets if d["bar"]), None) or "1d"
    bars = [bar]
    if instruments and not declared["legs"]:
        bars = alpha_setup_align.bars_of(recipe, _series(settings))
    starts = [d["first"] for d in datasets if d["first"]]
    ends = [d["last"] for d in datasets if d["last"]]
    data_start, data_end = (max(starts) if starts else None), (min(ends) if ends else None)
    warmup = declared["lookback"] or 0
    start = recipe.get("start") or (first_start(data_start, warmup, bar) if data_start else None)
    return {
        "data_start": data_start,
        "data_end": data_end,
        "start": _day(start),
        "end": _day(recipe.get("end")) or data_end,
        "bars": bars,
        "bar": bar,
        "warmup_bars": warmup,
        "warmup_derived": declared["lookback"] is not None,
        "timezone": "UTC",
    }


def _param(param: registry.ParamSpec) -> dict[str, Any]:
    return {
        "name": param.name,
        "kind": param.type,
        "default": param.default,
        "choices": list(param.choices) if param.choices is not None else None,
        "min": param.min,
        "max": param.max,
        "step": param.step,
        "grid_from": param.grid[0] if param.grid else None,
        "grid_to": param.grid[1] if param.grid else None,
    }


def resolve(
    settings: Settings, name: str, dataset: str | None = None, bar: str | None = None
) -> dict[str, Any]:
    """The SPEC of the alpha ``name`` (``vt.alphas.setup.v1``'s ``spec``), read without running
    it. ``dataset`` names the data of an alpha that has no ``data=`` recipe, or replaces it;
    ``bar`` is the bar the datasets' dropped bars are counted at."""
    path, source, declared = locate(settings, name)
    datasets = datasets_of(settings, declared, dataset, bar)
    targets = targets_of(declared, datasets)
    profiles = profiles_of(settings, declared)
    known = [p["name"] for p in profiles]
    named = [leg["profile"] for leg in declared["legs"]] or [
        t["profile"] for t in declared["targets"] if t["profile"]
    ]
    chosen = list(dict.fromkeys(named)) or (
        [DEFAULT_PROFILE] if DEFAULT_PROFILE in known else known[:1]
    )
    order = chosen + [p for p in known if p not in chosen]
    if declared["legs"]:
        symbols = [next(t["symbol"] for t in targets if t["id"] == declared["legs"][0]["target"])]
    else:
        symbols = list(dict.fromkeys(t["symbol"] for t in targets)) or [ALL_SYMBOLS]
    return {
        "name": declared["name"],
        "summary": declared["description"],
        "declared": declared["declared"],
        "file": path.name,
        "source_hash": registry.source_hash(source),
        "params": [_param(p) for p in declared["params"]],
        "datasets": datasets,
        "dataset": dataset,
        "targets": targets,
        "time": _time(settings, declared, datasets, dataset is not None),
        "legs": list(declared["legs"]),
        "profiles": sorted(profiles, key=lambda p: order.index(p["name"])),
        "chosen_profiles": chosen,
        "symbols": symbols,
        "per_symbol_params": False,
        "pooled_across_profiles": False,
        "lookahead": "the prefix check runs before every backtest of the matrix",
    }


# ---- a setup: the values, the checks and the matrix -------------------------------------------


def _values(spec: dict[str, Any], given: dict[str, str]) -> dict[str, Any]:
    by_name = {p["name"]: p for p in spec["params"]}
    unknown = sorted(set(given) - set(by_name))
    if unknown:
        raise ConfigError(
            f"alpha '{spec['name']}' has no parameter {', '.join(unknown)}. "
            f"Parameters: {', '.join(by_name) or 'none'}."
        )
    out = {name: p["default"] for name, p in by_name.items()}
    for name, raw in given.items():
        param = registry.ParamSpec(
            name,
            by_name[name]["kind"],
            by_name[name]["default"],
            tuple(by_name[name]["choices"] or ()) or None,
        )
        out[name] = registry._convert(param, raw)
    return out


def _axis_size(param: dict[str, Any], low: float, high: float) -> int:
    """How many values the grid ``low..high`` of ``param`` has, counted without building it."""
    step = param["step"] or 1
    span = (high - low) / step
    if not all(math.isfinite(v) for v in (low, high, span)):
        raise ConfigError(f"the grid of {param['name']} must have finite bounds.")
    return max(math.floor(span + 1e-9) + 1, 0)


def _axis(param: dict[str, Any], low: float, high: float) -> list[Any]:
    step = param["step"] or 1
    count = _axis_size(param, low, high)
    if count > HARD_CAP:
        raise ConfigError(f"the grid of {param['name']} has {count} values, above {HARD_CAP}.")
    values = [low + i * step for i in range(count)]
    if param["kind"] == "int":
        return [round(v) for v in values]
    return [round(v, 12) for v in values]


def _legs(spec: dict[str, Any], given: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each leg's id, profile and leverage: the declared ones with what was given."""
    ids = [leg["id"] for leg in spec["legs"]]
    unknown = sorted(set(given) - set(ids))
    if unknown:
        raise ConfigError(
            f"alpha '{spec['name']}' has no leg {', '.join(unknown)}. "
            f"Legs: {', '.join(ids) or 'none'}."
        )
    out = []
    for leg in spec["legs"]:
        mine = given.get(leg["id"], {})
        leverage = float(mine.get("leverage", leg["leverage"]))
        if not math.isfinite(leverage) or leverage <= 0:
            raise ConfigError(f"leg {leg['id']}: leverage must be a number above 0.")
        out.append(
            {"id": leg["id"], "profile": mine.get("profile", leg["profile"]), "leverage": leverage}
        )
    return out


def _start(spec: dict[str, Any], bar: str) -> str | None:
    """The first start at ``bar``: the later of the SPEC's and the first with the warmup filled."""
    time = spec["time"]
    if bar == time["bar"] or not time["data_start"]:
        start: str | None = time["start"]
        return start
    first = first_start(time["data_start"], time["warmup_bars"], bar)
    return max(time["start"] or first, first)


def setup_of(
    spec: dict[str, Any],
    *,
    values: dict[str, str] | None = None,
    grid: dict[str, tuple[float, float]] | None = None,
    start: str | None = None,
    end: str | None = None,
    profiles: list[str] | None = None,
    symbols: list[str] | None = None,
    bar: str | None = None,
    legs: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A setup of ``spec``: the defaults with what was given. ``grid`` maps a parameter to its
    range; a parameter the code gives a grid starts with that one when ``grid`` is ``None``.
    ``legs`` maps a leg id to a ``profile`` or ``leverage`` that replaces the declared one."""
    if grid is None:
        grid = {
            p["name"]: (p["grid_from"], p["grid_to"])
            for p in spec["params"]
            if p["grid_from"] is not None
        }
    unknown = sorted(set(grid) - {p["name"] for p in spec["params"]})
    if unknown:
        raise ConfigError(f"--grid names {', '.join(unknown)}, which is not a parameter.")
    if bar is not None:
        bar_seconds(bar)
    bar = bar or spec["time"]["bar"]
    leg_setup = _legs(spec, legs or {})
    chosen = list(dict.fromkeys(leg["profile"] for leg in leg_setup)) or spec["chosen_profiles"]
    return {
        "values": _values(spec, values or {}),
        "grid": {k: (float(v[0]), float(v[1])) for k, v in grid.items()},
        "start": start or _start(spec, bar),
        "end": end or spec["time"]["end"],
        "bar": bar,
        "profiles": list(dict.fromkeys(profiles)) if profiles is not None else list(chosen),
        "symbols": list(symbols) if symbols else list(spec["symbols"]),
        "legs": leg_setup,
    }


def _sizes(spec: dict[str, Any], setup: dict[str, Any], mode: str) -> list[int]:
    """How many values each parameter takes, as :func:`axes` gives them, built for none."""
    out: list[int] = []
    for param in spec["params"]:
        name = param["name"]
        if mode == "grid" and name in setup["grid"] and param["kind"] in ("int", "float"):
            out.append(_axis_size(param, *setup["grid"][name]))
        elif mode == "grid" and name in setup["grid"] and param["kind"] == "bool":
            out.append(2)
        elif mode == "grid" and name in setup["grid"] and param["kind"] == "choice":
            out.append(len(param["choices"] or []))
        else:
            out.append(1)
    return out


def axes(spec: dict[str, Any], setup: dict[str, Any], mode: str) -> dict[str, list[Any]]:
    """The values each parameter takes: one, or its grid in ``grid`` mode."""
    out: dict[str, list[Any]] = {}
    for param in spec["params"]:
        name = param["name"]
        if mode == "grid" and name in setup["grid"] and param["kind"] in ("int", "float"):
            out[name] = _axis(param, *setup["grid"][name])
        elif mode == "grid" and name in setup["grid"] and param["kind"] == "bool":
            out[name] = [False, True]
        elif mode == "grid" and name in setup["grid"] and param["kind"] == "choice":
            out[name] = list(param["choices"] or [])
        else:
            out[name] = [setup["values"][name]]
    return out


def trials(spec: dict[str, Any], setup: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    """Every parameter set of one cell, in a stable order."""
    found = axes(spec, setup, mode)
    names = list(found)
    return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*found.values())]


def cells(spec: dict[str, Any], setup: dict[str, Any]) -> list[dict[str, str]]:
    """The cells of the matrix, ``{key, symbol, profile}``: each symbol under each profile; an
    alpha with legs is one cell whose profile joins the legs' own."""
    if spec["legs"]:
        profile = " + ".join(leg["profile"] for leg in setup.get("legs") or spec["legs"])
        return [
            {
                "key": f"{setup['symbols'][0]}|{profile}",
                "symbol": setup["symbols"][0],
                "profile": profile,
            }
        ]
    return [
        {"key": f"{symbol}|{profile}", "symbol": symbol, "profile": profile}
        for symbol in setup["symbols"]
        for profile in setup["profiles"]
    ]


def plan(spec: dict[str, Any], setup: dict[str, Any], mode: str) -> dict[str, Any]:
    """The size and cost of the run: cells, trials per cell, all trials, an estimate in
    seconds, and whether it waits for ``--confirm`` or is refused."""
    count = len(cells(spec, setup))
    per = math.prod(_sizes(spec, setup, mode))
    total = count * per
    return {
        "mode": mode,
        "cells": count,
        "trials_per_cell": per,
        "trials": total,
        "seconds_estimate": round(total * SECONDS_PER_TRIAL),
        "soft_cap": SOFT_CAP,
        "hard_cap": HARD_CAP,
        "needs_confirm": total > SOFT_CAP,
    }
