"""A candidate's source, its prefix check, its target at gross 1 and its daily net returns
(Spec 40 sections 3.1 and 8.2). A candidate always runs from a source text through
``registry.load_source``, with the import check on, never from its file."""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from vector_trading import _core, ta
from vector_trading.fence import ALPHA_MODULE
from vector_trading.host import evaluate, load_source, registry, resolve_params
from vector_trading.services import check as check_service
from vector_trading.services import parity
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db
from vector_trading.services.strategies.errors import invalid
from vector_trading.services.strategies.panel import Bars, day_of, start_after

#: Names that make an alpha run other registered alphas, whose code a version would not pin.
_OTHER_ALPHAS = frozenset({"get_alpha", "combine_alphas"})


@dataclass(frozen=True)
class Source:
    alpha: str
    params: dict[str, Any]
    text: str
    source_hash: str
    first_saved: str


@dataclass(frozen=True)
class Member:
    source: Source
    #: The alpha's target scaled to gross 1 at every bar, one value per row of the panel.
    target: list[float]
    first_day: date | None
    #: Daily net returns from ``first_day``.
    returns: dict[date, float]


@dataclass(frozen=True)
class Setup:
    """What every backtest of one fit shares."""

    settings: Settings
    dataset: str
    fingerprint: str
    bars: Bars
    profile: Any
    config: Any
    risk: Any

    @property
    def cash(self) -> float:
        return float(self.config.initial_cash)

    @property
    def days_per_year(self) -> int:
        return int(self.profile.trading_days_per_year)

    @property
    def risk_free(self) -> float:
        return float(self.config.risk_free_rate)


def reaches_other_alphas(text: str) -> bool:
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Name) and node.id in _OTHER_ALPHAS:
            return True
        if isinstance(node, ast.Attribute) and node.attr in _OTHER_ALPHAS:
            return True
        if isinstance(node, ast.alias) and node.name in _OTHER_ALPHAS:
            return True
    return False


def forget_operators(text: str) -> None:
    """Drop the custom operators an earlier load of this very source registered, so it can be
    loaded again (``register_ta`` refuses a name that is taken)."""
    module = f"{ALPHA_MODULE}{registry.source_hash(text)}"
    with registry._FRESH:
        registry._forget_operators(list(registry._own_operators(module)))


def load_pinned(text: str, alpha: str) -> Any:
    """The ``AlphaSpec`` of ``alpha`` in the source ``text``."""
    forget_operators(text)
    for spec in load_source(text):
        if spec.name == alpha:
            return spec
    raise invalid([("candidates", f"the pinned source of '{alpha}' registers no such alpha.")])


def require_operators(settings: Settings, operators: Sequence[Sequence[str]]) -> None:
    """Make the custom operators of a pinned fit the ones in this process: a missing one is
    loaded from the source store, and another one under its name is refused."""
    rows, _ = registry.operator_sources()
    present = {name: digest for name, digest, _ in rows}
    for name, digest in operators:
        if name in present and present[name] != digest:
            raise invalid(
                [
                    (
                        "operators",
                        f"the custom operator {name} of this process is not the pinned one "
                        f"(source {digest}).",
                    )
                ]
            )
    for digest in sorted({digest for name, digest in operators if name not in present}):
        with db.connect(settings) as conn:
            held = db.source(conn, digest)
        if held is None:
            raise invalid([("operators", f"the source store has no operator source {digest}.")])
        forget_operators(held["source"])
        load_source(held["source"])


def run(setup: Setup, source: Source, index: int, cancel: Any = None) -> Member:
    """Check, evaluate and back-test one candidate over the whole period."""
    bars = setup.bars
    request = {
        "dataset": setup.dataset,
        "alpha": source.alpha,
        "source": source.text,
        "params": source.params,
    }
    keep: dict[str, Any] = {}
    forget_operators(source.text)
    with check_service.loaded_window(bars.df, setup.fingerprint):
        report = check_service.run_check(setup.settings, request, cancel, keep)
    if report.prefix_status != "PASS":
        raise invalid(
            [
                (
                    f"candidates[{index}].alpha",
                    f"{source.alpha} fails the prefix check on {setup.dataset} (Spec 06).",
                )
            ]
        )
    spec = load_pinned(source.text, source.alpha)
    params = resolve_params(spec, source.params)
    weights = evaluate(spec, bars.df, params)
    parity.verify_run(bars.df, weights, keep)
    target = ta.cs_scale(weights).fillna(0.0).to_list()
    first = _first_day(bars, report, weights.to_list())
    returns: dict[date, float] = {}
    if first is not None:
        result = simulate(setup, bars, target, bars.days[0], cancel=cancel)
        returns = daily_returns(result.equity, setup.cash, first)
    return Member(source, target, first, returns)


def _first_day(bars: Bars, report: Any, weights: Sequence[Any]) -> date | None:
    """The first day after the candidate's warm-up: its measured lookback, else its declared
    one, else the first bar it gives a value."""
    measured = report.lookback_measured
    if report.lookback_status == "UNBOUNDED" or measured is None:
        measured = report.lookback_declared
    if measured is not None:
        warm = bars.day_of_bar(int(measured))
    else:
        valued = [bars.ns[i] for i, value in enumerate(weights) if value is not None]
        if not valued:
            return None
        warm = day_of(min(valued))
    return next((d for d in bars.days if d >= warm), None)


def simulate(
    setup: Setup,
    bars: Bars,
    target: list[float],
    first: date,
    last: date | None = None,
    costs: bool = True,
    cancel: Any = None,
) -> Any:
    """The engine over ``first`` to ``last`` with the fit's settings. Earlier bars are in the
    panel and the account does not trade them."""
    panel = bars.frame({"vt_target": target}, last)
    profile, config = setup.profile, setup.config.replace(start=start_after(first))
    if not costs:
        profile, config = without_costs(profile, config)
    return _core.simulate(
        panel, panel["vt_target"], profile, config=config, risk=setup.risk, cancel=cancel
    )


def without_costs(profile: Any, config: Any) -> tuple[Any, Any]:
    """The profile and config with fees and slippage at 0 (section 5.2)."""
    fields: Mapping[str, Any] = profile.to_dict()
    free = {
        key: 0.0
        for key in ("taker_fee_bps", "maker_fee_bps", "sell_tax_bps", "fee_per_contract")
        if fields.get(key) is not None
    }
    return (
        _core.MarketProfile.from_dict({**fields, **free}),
        config.replace(slippage_bps=0.0),
    )


def daily_returns(equity: Mapping[str, list[Any]], cash: float, first: date) -> dict[date, float]:
    """The change of the last equity of each UTC day, from ``first``."""
    last: dict[date, float] = {}
    for moment, value in zip(equity["datetime"], equity["equity"], strict=True):
        last[day_of(_ns(moment))] = value
    out = {}
    before = cash
    for day in sorted(last):
        if day >= first:
            out[day] = last[day] / before - 1.0 if before else 0.0
        before = last[day]
    return out


def _ns(moment: Any) -> int:
    return int(moment.timestamp() * 1_000_000) * 1000
