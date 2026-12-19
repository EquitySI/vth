"""The bars an alpha's data recipe can run at, and the bars each of its instruments drops
(``alphas setup``, UX11-04).

The counts come from the panel the store builds (``services/ohlcv.panel``): with a clock
(``align_to``), an instrument is stamped on the clock's bars with its latest closed bar no older
than ``tolerance_hours``, and a clock bar it has none for is dropped. With no clock, an instrument
stored only coarser than the run's bar cannot be put on it: its bars land on the panel's bars
only where their ends meet, and every other bar of the panel is dropped, never filled forward.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from vector_trading.errors import VectorTradingError
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.services.settings import Settings

SELECTION_KEYS = ("instruments", "read_at", "align_to", "tolerance_hours", "start", "end")


def held_sizes(series: list[dict[str, Any]], name: str) -> list[str]:
    """The bar sizes the store holds ``name`` at, finest first."""
    sizes = {s["interval"] for s in series if s.get("instrument") == name}
    return sorted((s for s in sizes if s in INTERVAL_SECONDS), key=INTERVAL_SECONDS.__getitem__)


def bars_of(recipe: dict[str, Any], series: list[dict[str, Any]]) -> list[str]:
    """The bars a run of ``recipe`` can take: its own first, then every size the clock (the
    ``align_to`` instrument, else the first) is held at or can be resampled up to."""
    own = str(recipe.get("interval") or "1d")
    clock = recipe.get("align_to") or recipe["instruments"][0]
    held = [INTERVAL_SECONDS[s] for s in held_sizes(series, clock)]
    out = [own]
    for size, length in INTERVAL_SECONDS.items():
        if size != own and any(length >= h and length % h == 0 for h in held):
            out.append(size)
    return out


def _selection(recipe: dict[str, Any], bar: str) -> dict[str, Any]:
    out = {k: recipe[k] for k in SELECTION_KEYS if recipe.get(k) is not None}
    out["interval"] = bar
    return out


def _times(settings: Settings, selection: dict[str, Any]) -> pl.Series:
    from vector_trading.services import ohlcv

    frame, _summary = ohlcv.panel_frame(settings, selection)
    return frame["datetime"].unique()


def _unaligned(
    settings: Settings, recipe: dict[str, Any], bar: str, series: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """The counts when no clock puts a coarser instrument on the run's bars."""
    want = INTERVAL_SECONDS[bar]
    coarse: dict[str, str] = {}
    for name in recipe["instruments"]:
        sizes = held_sizes(series, name)
        if sizes and INTERVAL_SECONDS[sizes[0]] > want:
            coarse[name] = sizes[0]
    rest = [n for n in recipe["instruments"] if n not in coarse]
    if not coarse or not rest:
        return {}
    base = {**_selection(recipe, bar), "instruments": rest}
    base.pop("align_to", None)
    try:
        ticks = _times(settings, base)
    except VectorTradingError:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for name, size in coarse.items():
        own = {**_selection(recipe, size), "instruments": [name]}
        own.pop("align_to", None)
        own.pop("read_at", None)
        try:
            ends = _times(settings, own)
        except VectorTradingError:
            ends = None
        if ends is not None:
            missed = int((~ticks.is_in(ends.implode())).sum())
            out[name] = {"bar": size, "dropped_bars": missed}
    return out


def dropped(
    settings: Settings, recipe: dict[str, Any], bar: str, series: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Instrument name to ``{bar, dropped_bars}`` at the run's ``bar``: the size the panel reads
    it at and the panel bars it has no value on. Empty when the store holds no data for it."""
    from vector_trading.services import ohlcv

    try:
        _frame, summary = ohlcv.panel(settings, _selection(recipe, bar))
    except VectorTradingError:
        return _unaligned(settings, recipe, bar, series)
    rows = {r["instrument"]: int(r["panel_rows"]) for r in summary}
    clock = recipe.get("align_to")
    most = rows.get(clock, 0) if clock else max(rows.values(), default=0)
    return {
        r["instrument"]: {"bar": r["read_at"], "dropped_bars": max(most - rows[r["instrument"]], 0)}
        for r in summary
    }


def dataset_at(settings: Settings, name: str, bar: str) -> str:
    """Build the panel of the alpha ``name``'s recipe at ``bar`` and return its dataset id."""
    from vector_trading.services import alpha_setup, ohlcv

    _path, _source, declared = alpha_setup.locate(settings, name)
    return ohlcv.build_for_alpha(settings, name, {**declared["data"], "interval": bar})
