"""One decision of a saved version on closed bars (Spec 40 sections 6 and 10.2): the members'
weighted targets netted into one target per instrument, then sized by the Rust ``Simulator``
like any alpha's decision. ``live run`` sends what it decides; ``strategies assign`` only
shows it as the orders of a switch.

A member's value at a bar reads earlier bars only (the prefix check, Spec 06), so the targets
of every bar of a panel, computed in one pass, are the ones a decision at that bar computes
on the bars up to it: that is what ``targets_by_bar`` gives the stages to compare against.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from vector_trading import _core, ta
from vector_trading.errors import ConfigError
from vector_trading.host import evaluate, resolve_params
from vector_trading.services import data as data_service
from vector_trading.services import strategy_run
from vector_trading.services.paper import (
    BadBar,
    SignalBar,
    _iso,
    bad_until,
    load_priced,
    newest_bar,
    only_bad,
    undecided,
)
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import choice


@dataclass(frozen=True)
class VersionSignal:
    """What a version decides at one bar."""

    signal: SignalBar
    #: Each member's weighted target of each symbol at the bar.
    members: dict[str, dict[str, float]]
    #: The net target of each symbol: the members' targets added up, 0 for one that is not chosen.
    net: dict[str, float]


def signal_version(
    settings: Settings,
    run: strategy_run.VersionRun,
    *,
    cash: float,
    holdings: Mapping[str, tuple[float, float | None]],
    bar: datetime | None = None,
    max_order_value: float | None = None,
    max_orders_per_bar: int | None = None,
    leave_out_bad: bool = False,
    symbols: Iterable[str] | None = None,
) -> VersionSignal:
    """The targets and order intents of ``run`` at the closed bar ``bar`` (the newest by
    default) of its own dataset, against an account that holds ``holdings`` and ``cash``.

    The profile, the backtest settings and the risk settings are the ones the version pins.
    ``holdings`` maps a symbol to ``(signed qty, average price or None)``; a missing price is
    the bar's close. ``leave_out_bad`` is that of :func:`~vector_trading.services.paper.signal_bar`:
    a bar with a bad price counts as missing, and without a good one nothing is decided.
    ``symbols`` are the ones a person chose (section 10.6): the version decides on its whole
    dataset, then every other symbol has the target 0."""
    bad: dict[str, list[BadBar]] = {}
    if leave_out_bad:
        panel, bad = load_priced(settings, run.dataset, run.profile)
    else:
        panel = data_service.load_panel(settings, run.dataset, profile=run.profile)
    latest = panel.end
    if latest is None:
        raise ConfigError(f"dataset '{run.dataset}' has no bars.")
    latest = newest_bar(panel, bad) or latest
    if bar is not None:
        bar = (bar.replace(tzinfo=UTC) if bar.tzinfo is None else bar).astimezone(UTC)
        if bar > latest:
            raise ConfigError(
                f"bar {_iso(bar)} is after the newest bar {_iso(latest)} of '{run.dataset}'."
            )
    decision = latest if bar is None else bar
    if only_bad(panel, bad, decision):
        return VersionSignal(undecided(run.name, run.profile_id, decision, panel, bad), {}, {})
    if bar is not None:
        panel = panel.slice_time(None, bar)
        if panel.end != bar:
            raise ConfigError(
                f"bar {_iso(bar)} is not a bar end in '{run.dataset}'. "
                f"The dataset ends at {_iso(latest)}."
            )
    last = panel.end
    if last is None:
        raise ConfigError(f"bar {_iso(bar) if bar else 'the newest bar'} is before the first bar.")
    members = run.targets(panel, last)
    net = choice.only(run.net(members), symbols)
    times, names = panel["datetime"].to_list(), panel["symbol"].to_list()
    bars: dict[str, tuple[float, float, float, float, float]] = {}
    for when, symbol, open_, high, low, close, volume in zip(
        times,
        names,
        panel["open"].to_list(),
        panel["high"].to_list(),
        panel["low"].to_list(),
        panel["close"].to_list(),
        panel["volume"].to_list(),
        strict=True,
    ):
        if when == last:
            bars[symbol] = (open_, high, low, close, volume)
    held: dict[str, tuple[float, float]] = {}
    for symbol, (qty, price) in holdings.items():
        if price is None:
            if symbol not in bars:
                raise ConfigError(
                    f"holding '{symbol}' has no average price and no bar at {_iso(last)}."
                )
            price = bars[symbol][3]
        held[symbol] = (float(qty), float(price))
    cost = sum(q * p for q, p in held.values())
    sim = _core.Simulator(
        run.profile,
        {**run.config, "initial_cash": cash + cost},
        run.risk,
        max_order_value=max_order_value,
        max_orders_per_bar=max_orders_per_bar,
    )
    if held:
        sim.seed_positions(held)
    out = sim.step(last, bars, net)
    signal = SignalBar(
        bar_end=last,
        alpha=run.name,
        profile=run.profile_id,
        targets=out["positions"],
        intents=sim.pending(),
        rejections=out["rejections"],
        closes={symbol: row[3] for symbol, row in bars.items()},
        interval=panel.interval,
        latest=latest,
        bad=bad_until(bad, last),
    )
    return VersionSignal(signal, members, net)


def targets_by_bar(
    settings: Settings, run: strategy_run.VersionRun
) -> dict[datetime, dict[str, float]]:
    """The net target of every symbol at every bar of the version's dataset: the version's
    backtest, bar by bar."""
    panel = data_service.load_panel(settings, run.dataset, profile=run.profile)
    times, symbols = panel["datetime"].to_list(), panel["symbol"].to_list()
    net: dict[datetime, dict[str, float]] = {}
    for source in run.sources:
        spec = run.specs[source.alpha]
        raw = evaluate(spec, panel, resolve_params(spec, source.params))
        part = (ta.cs_scale(raw).fillna(0.0) * run.weights[source.alpha]).to_list()
        for when, symbol, value in zip(times, symbols, part, strict=True):
            row = net.setdefault(when, {})
            row[symbol] = row.get(symbol, 0.0) + value
    return net


def within(seen: Mapping[str, float], backtest: Mapping[str, float], tolerance: float) -> bool:
    """Whether every instrument's target is within ``tolerance`` of the backtest's: a symbol
    one side lacks counts as 0."""
    return all(
        abs(seen.get(symbol, 0.0) - backtest.get(symbol, 0.0)) <= tolerance
        for symbol in sorted({*seen, *backtest})
    )
