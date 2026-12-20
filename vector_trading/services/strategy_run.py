"""A saved strategy version run as one alpha (Spec 40 sections 6, 8.2 and 10.1): its members
from their pinned sources, their targets netted with the version's weights into one target per
instrument, and each member's contribution with the residual.

The version pins its alphas, data, profile, backtest and risk settings. A run of it chooses only
the period, the account size and whether the pre-check runs.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vector_trading import _core, ta
from vector_trading.errors import ConfigError
from vector_trading.host import evaluate, registry, resolve_params
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import parity
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db, members, versions
from vector_trading.services.strategies.errors import invalid

#: The backtest settings a run of a version may still choose.
OPEN_CONFIG = ("initial_cash", "check", "check_samples")
#: Each member's weighted target of each symbol at one bar.
Targets = Mapping[str, Mapping[str, float]]


def net(targets: Targets) -> dict[str, float]:
    """One target per symbol: the members' weighted targets added up in name order."""
    out: dict[str, float] = {}
    for name in sorted(targets):
        for symbol, value in targets[name].items():
            out[symbol] = out.get(symbol, 0.0) + value
    return out


class Contributions:
    """Each member's weighted target times the instrument's close-to-close return to its next
    bar, times the equity at the decision, over the initial cash. Before costs."""

    def __init__(self, cash: float, names: Sequence[str]) -> None:
        self.cash = cash
        self.total = dict.fromkeys(sorted(names), 0.0)
        #: The decision of each symbol that waits for its next bar.
        self._open: dict[str, tuple[float, float, dict[str, float]]] = {}

    def settle(self, closes: Mapping[str, float]) -> None:
        """Count the open decision of every symbol that has this bar."""
        for symbol in sorted(closes):
            held = self._open.pop(symbol, None)
            if held is None:
                continue
            close, equity, targets = held
            move = closes[symbol] / close - 1.0
            for name in sorted(targets):
                self.total[name] += targets[name] * move * equity / self.cash

    def decide(self, closes: Mapping[str, float], equity: float, targets: Targets) -> None:
        """Hold the targets decided at this bar until each symbol's next one."""
        for symbol, close in closes.items():
            row = {name: of[symbol] for name, of in targets.items() if symbol in of}
            if row and close:
                self._open[symbol] = (close, equity, row)


def rows(
    weights: Mapping[str, float],
    contributions: Mapping[str, float] | None,
    total_return: float | None,
) -> tuple[list[dict[str, Any]], float | None]:
    """The ``members`` and the ``residual`` of a document: netting, costs and limits are what
    the contributions leave of the total return. Both are empty before the first bar."""
    found = [
        {
            "alpha": name,
            "weight": weights[name],
            "contribution": None if contributions is None else contributions.get(name, 0.0),
        }
        for name in sorted(weights)
    ]
    if contributions is None or total_return is None:
        return found, None
    return found, total_return - sum(contributions.get(name, 0.0) for name in sorted(weights))


@dataclass
class VersionRun:
    """A version with its members loaded. ``name`` and ``source_hash`` identify it where a run
    names its alpha."""

    #: ``NAME@V``.
    name: str
    strategy: str
    version: int
    dataset: str
    interval: str
    profile_id: str
    profile: Any
    config: dict[str, Any]
    risk: dict[str, Any]
    sources: list[members.Source]
    weights: dict[str, float]
    specs: dict[str, Any]
    source_hash: str
    #: A version has no data recipe: it names its dataset.
    data: None = None

    @property
    def identity(self) -> dict[str, Any]:
        return {"name": self.strategy, "version": self.version}

    def tally(self, cash: float) -> Contributions:
        return Contributions(float(cash), list(self.weights))

    def net(self, targets: Targets) -> dict[str, float]:
        return net(targets)

    def _load(self, source: members.Source) -> Any:
        spec = self.specs[source.alpha] = members.load_pinned(source.text, source.alpha)
        return spec

    def weigh(
        self,
        settings: Settings,
        request: Mapping[str, Any],
        config: Any,
        df: Any,
        fingerprint: str,
        cancel: Any,
    ) -> tuple[int | None, Any, int, dict[str, list[float]]]:
        """The net target of every row of a backtest, after the pre-check of every member:
        ``(bars checked, net target, evaluation ms, each member's weighted target)``."""
        checked: int | None = None
        total: Any = None
        parts: dict[str, list[float]] = {}
        spent = 0.0
        for source in self.sources:
            fresh: dict[str, Any] = {}
            one = {**request, "alpha": source.alpha, "source": source.text, "params": source.params}
            members.forget_operators(source.text)
            checked = check_service.precheck(settings, one, config, df, fingerprint, cancel, fresh)
            spec = self._load(source)
            started = time.monotonic()
            raw = evaluate(spec, df, resolve_params(spec, source.params))
            spent += time.monotonic() - started
            parity.verify_run(df, raw, fresh)
            part = ta.cs_scale(raw).fillna(0.0) * self.weights[source.alpha]
            parts[source.alpha] = part.to_list()
            total = part if total is None else total + part
        return checked, total, int(spent * 1000), parts

    def results(
        self, df: Any, parts: Mapping[str, list[float]], result: Any, cash: float
    ) -> dict[str, Any]:
        """What a backtest of a version adds: its ``strategy``, ``members`` and ``residual``."""
        times, symbols = df["datetime"].to_list(), df["symbol"].to_list()
        price = df["close"].to_list()
        if "adj_factor" in df.columns:
            price = [c * f for c, f in zip(price, df["adj_factor"].to_list(), strict=True)]
        at: dict[Any, list[int]] = defaultdict(list)
        for i, moment in enumerate(times):
            at[moment].append(i)
        equity = dict(zip(result.equity["datetime"], result.equity["equity"], strict=True))
        sums = Contributions(cash, list(parts))
        for moment in sorted(at):
            closes = {symbols[i]: price[i] for i in at[moment]}
            sums.settle(closes)
            if moment in equity:
                targets = {n: {symbols[i]: parts[n][i] for i in at[moment]} for n in parts}
                sums.decide(closes, equity[moment], targets)
        found, residual = rows(self.weights, sums.total, result.metrics.get("total_return"))
        return {"strategy": self.identity, "members": found, "residual": residual}

    def targets(self, panel: Any, when: Any) -> dict[str, dict[str, float]]:
        """Each member's weighted target of every symbol at the bar that ends at ``when``."""
        times, symbols = panel["datetime"].to_list(), panel["symbol"].to_list()
        out: dict[str, dict[str, float]] = {}
        for source in self.sources:
            spec = self.specs[source.alpha]
            raw = evaluate(spec, panel, resolve_params(spec, source.params))
            part = (ta.cs_scale(raw).fillna(0.0) * self.weights[source.alpha]).to_list()
            out[source.alpha] = {
                s: v for t, s, v in zip(times, symbols, part, strict=True) if t == when
            }
        return out

    def ready(self, settings: Settings, dataset: str, cancel: Any = None) -> int:
        """The refusals of a paper start, for every member on the feed's dataset (Spec 15
        section 9), on the trading day of the version's profile. Returns the bars the session
        needs before it decides."""
        times = data_service.load_panel(settings, dataset)["datetime"].to_list()
        bar_ends = sorted(set(times))
        fingerprint = data_service.dataset_info(settings, dataset)["fingerprint"]
        needed = 0
        for source in self.sources:
            keep: dict[str, Any] = {}
            request = {
                "dataset": dataset,
                "alpha": source.alpha,
                "source": source.text,
                "params": source.params,
            }
            members.forget_operators(source.text)
            panel = data_service.load_panel(settings, dataset, profile=self.profile)
            with check_service.loaded_window(panel, fingerprint):
                report = check_service.run_check(settings, request, cancel, keep)
            self._load(source)
            if report.prefix_status != "PASS":
                raise ConfigError(
                    f"{self.name}: its alpha {source.alpha} does not pass the prefix test on "
                    f"'{dataset}' ({report.prefix_status}). Give the feed more history."
                )
            lookback = report.lookback_measured
            if report.lookback_status == "UNBOUNDED" or lookback is None:
                lookback = report.lookback_declared
            if lookback is None:
                # A recursive alpha: it is warm from the first bar it gives a value.
                valued = [t for t, v in zip(times, keep["weights"], strict=True) if v is not None]
                lookback = bar_ends.index(min(valued)) if valued else len(bar_ends)
            needed = max(needed, int(lookback) + 2)
        if needed > len(bar_ends):
            raise ConfigError(
                f"{self.name} needs {needed} bars of history and '{dataset}' has {len(bar_ends)}."
            )
        return needed


def load(settings: Settings, ref: str) -> VersionRun:
    """``NAME@V`` with its members loaded from the source store, never from their files."""
    row = versions.row_of(settings, ref)
    pins = row["pins"]
    members.require_operators(settings, pins["operators"])
    pinned = sorted(pins["members"], key=lambda m: m["alpha"])
    with db.connect(settings) as conn:
        held = {m["alpha"]: db.source(conn, m["source_hash"]) for m in pinned}
    sources, specs = [], {}
    for member in pinned:
        name = member["alpha"]
        found = held[name]
        if found is None:
            raise invalid([("version", f"the source store has no source of '{name}'.")])
        sources.append(
            members.Source(
                name,
                member["params"],
                found["source"],
                member["source_hash"],
                member["first_saved"],
            )
        )
        specs[name] = members.load_pinned(found["source"], name)
    config = {
        key: value
        for key, value in pins["backtest"].items()
        if key not in ("start", "end") and value is not None
    }
    identity = [[m["alpha"], m["source_hash"], m["params"], m["weight"]] for m in pinned]
    return VersionRun(
        name=f"{row['strategy']}@{row['version']}",
        strategy=row["strategy"],
        version=row["version"],
        dataset=pins["data"]["dataset"],
        interval=pins["data"]["interval"],
        profile_id=pins["profile"]["id"],
        profile=_core.MarketProfile.from_dict(pins["profile"]["content"]),
        config=config,
        risk={key: value for key, value in pins["risk"].items() if value is not None},
        sources=sources,
        weights={m["alpha"]: float(m["weight"]) for m in pinned},
        specs=specs,
        source_hash=registry.source_hash(repr(identity)),
    )


def resolve(settings: Settings, request: Mapping[str, Any]) -> tuple[VersionRun, dict[str, Any]]:
    """The version a request names, and the request with what it pins filled in. A request that
    would change anything the version pins is refused."""
    run = load(settings, str(request["strategy"]))
    asked = [
        key
        for key in ("source", "combine", "params", "sectors", "instruments", "unsafe_imports")
        if request.get(key)
    ]
    if (request.get("range") or {}).get("symbols"):
        asked.append("symbols")
    pinned = {"alpha": run.name, "dataset": run.dataset, "profile": run.profile_id}
    asked += [k for k, value in pinned.items() if request.get(k) not in (None, "", value)]
    if request.get("risk") and request["risk"] != run.risk:
        asked.append("risk")
    config = dict(request.get("config") or {})
    asked += [
        f"config.{key}"
        for key in sorted(config)
        if key not in OPEN_CONFIG and config[key] != run.config.get(key)
    ]
    if asked:
        raise ConfigError(
            f"{run.name} pins its alphas, data, profile, backtest and risk settings; take out: "
            f"{', '.join(asked)}."
        )
    filled = {**request, **pinned, "risk": dict(run.risk), "config": {**run.config, **config}}
    return run, filled


def leg_problems(
    run: VersionRun, profile_id: str, dataset_id: str, risk: Any
) -> list[tuple[str, str]]:
    """``(leg field, message)`` of each pin a book leg that runs ``run`` would change (Spec 10
    section 13.2): the leg's profile and dataset must be the version's, and a ``risk`` it gives
    must be the version's own."""
    found = []
    if profile_id and profile_id != run.profile_id:
        found.append(
            (
                "profile",
                f"must be the profile of {run.name}, '{run.profile_id}', not '{profile_id}'.",
            )
        )
    if dataset_id and dataset_id != run.dataset:
        found.append(
            ("dataset", f"must be the dataset of {run.name}, '{run.dataset}', not '{dataset_id}'.")
        )
    if risk is not None and risk != run.risk:
        found.append(("risk", f"{run.name} pins its risk settings: take out the leg's risk."))
    return found


def start_paper(settings: Settings, opts: Any, cancel: Any = None) -> VersionRun:
    """The version a paper session of ``opts`` runs, with what it pins put into ``opts`` after
    the refusals of a paper start: a version that is not reproducible first (Spec 40 section
    10.3), then those of every member."""
    from vector_trading.services.strategies import evidence  # it imports this module

    evidence.before_paper(settings, str(opts.strategy))
    run, filled = resolve(
        settings,
        {
            "strategy": opts.strategy,
            "alpha": opts.alpha,
            "profile": opts.profile,
            "params": opts.params,
            "config": opts.config,
            "risk": opts.risk,
            "sectors": opts.sectors,
        },
    )
    interval = data_service.dataset_info(settings, opts.dataset).get("interval") or "1d"
    if interval != run.interval:
        raise ConfigError(
            f"{run.name} runs on {run.interval} bars and '{opts.dataset}' has {interval} bars."
        )
    needed = run.ready(settings, opts.dataset, cancel)
    if needed > opts.buffer_bars:
        raise ConfigError(f"{run.name} needs {needed} bars: raise --buffer-bars.")
    opts.alpha, opts.profile = run.name, run.profile_id
    opts.config, opts.risk = filled["config"], filled["risk"]
    opts.min_bars = opts.min_bars or needed
    return run
