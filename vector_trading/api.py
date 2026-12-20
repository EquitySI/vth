"""The public functions of ``vector_trading`` (Spec 03 section 8), as thin calls of the services.

Each run builds the request the CLI builds and calls the same service, so every check the
service runs (the import check, the prefix pre-check, the profile and instruments rules) runs
here too. The panel a run is given is written to a private temporary home for that call: the
services read datasets by id, and nothing is written under ``VT_HOME``. The alphas directory is
that of ``VT_HOME`` (or ``VT_ALPHAS_DIR``).

Every function here, and the ``BacktestEngine`` and ``SnapshotStore`` constructors, refuses to run
while alpha code is on the stack. That stops direct calls from an alpha file; like the import
check it is a lint, not a security boundary (D-13).
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import polars as pl
import yaml

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import callable_run, data_load, snapshot_api
from vector_trading.services import check as check_service
from vector_trading.services import compare as compare_service
from vector_trading.services import data as data_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import profiles as profile_service
from vector_trading.services.optimize_config import DEFAULTS as OPTIMIZE_DEFAULTS
from vector_trading.services.optimize_config import OptimizeConfig
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

CheckReport = check_service.CheckReport
Page = snapshot_api.Page
RunRecord = snapshot_api.RunRecord
StepRecord = snapshot_api.StepRecord

#: The dataset id of the panel a run is given, inside its temporary home.
PANEL_ID = "panel"
DEFAULT_PROFILE = "binance_spot"

log = logging.getLogger("vector_trading.api")

Profile = str | Path | _core.MarketProfile
Alpha = str | registry.AlphaSpec | Mapping[str, float] | Callable[..., Any]
Config = Mapping[str, Any] | None


def _not_from_alpha(name: str) -> None:
    """Refuse ``name`` while alpha code is on the stack (as ``load_source`` refuses to turn the
    import check off from alpha code). The refusal names no file and reads none."""
    if registry._alpha_on_stack():
        raise ConfigError(
            f"{name} cannot be called from alpha code: an alpha computes weights from the df it "
            "is given. Call it from your own script, or run the alpha with vth backtest."
        )


# -- data and profiles ----------------------------------------------------------------------------


def load_data(
    path: str | Path,
    profile: Profile | None = None,
    *,
    symbols: Sequence[str] | None = None,
    start: datetime | str | None = None,
    end: datetime | str | None = None,
    interval: str | None = None,
    validate: bool = True,
) -> _core.DataFrame:
    """The panel in the Parquet or CSV file ``path``, or in a folder of Parquet files (one per
    symbol; a file without a ``symbol`` column takes its file name), read by the rules of Spec 14
    section 3. Column names match without case, with their aliases; ``adj_close`` is ignored;
    times without a zone are UTC; dates without a time of day are stamped at the session close of
    ``profile`` (a :class:`DataError` without one). Each notice of the read is logged.

    ``symbols``, ``start`` and ``end`` (a datetime or ISO text, UTC without a zone, both
    included) cut the panel; ``interval`` is its bar interval instead of the inferred one. With
    ``validate`` the warnings of Spec 14 section 4 are logged, with the calendar rules when a
    ``profile`` is given. Its error rules are what a panel is: a file that breaks one raises
    :class:`DataError` either way."""
    _not_from_alpha("load_data()")
    source = data_load.source_path(path)
    checked = None if profile is None else _resolve_profile(profile)
    first = data_load.bound(start, "start")
    last = data_load.bound(end, "end")
    panel, notices = data_load.read(
        source, data_load.symbol_list(symbols), first, last, interval, checked
    )
    for notice in notices:
        log.warning("%s: %s", source.name, notice)
    if not validate:
        return cast(_core.DataFrame, panel)
    problems = data_load.problems(panel, checked)
    errors = [p for p in problems if p["severity"] == "error"]
    if errors:
        raise DataError(f"{source.name}: {errors[0]['message']} ({len(errors)} error(s) in all).")
    for line in data_service.warning_lines(problems):
        log.warning("%s: %s", source.name, line)
    return cast(_core.DataFrame, panel)


def get_profile(market_id: str) -> _core.MarketProfile:
    """The profile with this ``market_id`` (or a YAML file inside the profiles directory)."""
    _not_from_alpha("get_profile()")
    return cast(_core.MarketProfile, profile_service.get_profile(load_settings(), market_id))


def list_profiles() -> list[dict[str, Any]]:
    """Every known profile: ``{id, builtin, overrides, file, profile, valid, problems}``, an
    invalid file with its problems."""
    _not_from_alpha("list_profiles()")
    return profile_service.list_profiles(load_settings())


def load_profile_file(path: str | Path) -> _core.MarketProfile:
    """The profile in the YAML file ``path``, validated; ``extends`` names a known profile. The
    file may be anywhere, as a ``--profile`` a person types."""
    _not_from_alpha("load_profile_file()")
    settings = load_settings()
    found = profile_service.profile_path(settings, str(path), any_path=True)
    profile = profile_service.get_profile(settings, str(found), any_path=True)
    return cast(_core.MarketProfile, profile)


def _resolve_profile(profile: Profile) -> _core.MarketProfile:
    if isinstance(profile, _core.MarketProfile):
        return profile
    if isinstance(profile, Path) or profile_service.is_path(profile):
        return load_profile_file(profile)
    return get_profile(profile)


# -- the temporary home of a run ------------------------------------------------------------------


@contextmanager
def _home(data: Any, profile: Profile) -> Iterator[tuple[Settings, str]]:
    """Settings of a temporary home that holds ``data`` as dataset :data:`PANEL_ID` and the
    profile as a file of its own; the alphas directory is the user's. Removed afterwards."""
    if not isinstance(data, _core.DataFrame):
        raise ConfigError(
            f"data must be the DataFrame load_data() returns, got {type(data).__name__}."
        )
    resolved = _resolve_profile(profile)
    user = load_settings()
    with tempfile.TemporaryDirectory(prefix="vt-api-") as temp:
        root = Path(temp)
        settings = Settings(
            home=root,
            data_dir=root / "data",
            alphas_dir=user.alphas_dir,
            profiles_dir=root / "profiles",
            db_path=root / "vt.sqlite",
            max_jobs=user.max_jobs,
            max_upload_mb=user.max_upload_mb,
        )
        settings.data_dir.mkdir()
        settings.profiles_dir.mkdir()
        frame = pl.DataFrame({name: data[name].to_list() for name in data.columns})
        target = settings.data_dir / f"{PANEL_ID}.parquet"
        with data_service.locked(target):  # every dataset writer takes its lock
            data_service.write_parquet_atomic(frame, target)
        text = yaml.safe_dump(resolved.to_dict(), sort_keys=False)
        (settings.profiles_dir / f"{resolved.market_id}.yaml").write_text(text)
        yield settings, resolved.market_id


def _alpha(alpha: Alpha, params: Mapping[str, Any] | None) -> dict[str, Any]:
    """The request keys that name the alpha: a registered name, an ``AlphaSpec`` (by its name)
    or a blend ``{name: weight}`` (``backtest --combine``). A callable is named by the
    ``AlphaSpec`` of :func:`_callable`."""
    if isinstance(alpha, registry.AlphaSpec):
        alpha = alpha.name
    if isinstance(alpha, str):
        return {"alpha": alpha, "params": dict(params or {})}
    if isinstance(alpha, Mapping):
        if params:
            raise ConfigError("a blend runs its alphas with their defaults: give no params.")
        return {"combine": dict(alpha)}
    if callable(alpha):
        raise ConfigError(
            "a callable alpha runs only in backtest(), compare() and BacktestEngine.run(), with "
            "check=False. To check or optimize it, register it with @register_alpha in a file "
            "of the alphas directory and give its name."
        )
    raise ConfigError(
        f"alpha must be a registered alpha name, an AlphaSpec, a mapping of alpha names to "
        f"weights (the blend of backtest --combine) or a callable, got {type(alpha).__name__}."
    )


def _callable(alpha: Alpha, params: Mapping[str, Any] | None, config: Any) -> Any:
    """The ``AlphaSpec`` of a callable ``alpha`` (``None`` for any other alpha), which runs
    only with ``check=False`` in ``config`` (Spec 06 section 3.7); nothing is stored."""
    if not callable_run.is_callable(alpha):
        return None
    return callable_run.spec_of(alpha, params, _mapping(config))


def _mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    return dict(value.to_dict())


def _instruments(instruments: str | Path | Mapping[str, Any] | None) -> dict[str, Any] | None:
    """An instruments table: a CSV or Parquet file, read by the service, or its parsed form."""
    if instruments is None:
        return None
    if isinstance(instruments, Mapping):
        return dict(instruments)
    return instruments_service.read_instruments(instruments)


def _request(
    profile_id: str,
    alpha: Alpha,
    params: Mapping[str, Any] | None,
    config: Any,
    risk: Any,
    instruments: str | Path | Mapping[str, Any] | None,
) -> dict[str, Any]:
    request = {
        **_alpha(alpha, params),
        "dataset": PANEL_ID,
        "profile": profile_id,
        "config": _mapping(config),
        "risk": _mapping(risk),
    }
    table = _instruments(instruments)
    if table is not None:
        request["instruments"] = table
    return request


# -- runs -----------------------------------------------------------------------------------------


class BacktestEngine:
    """One backtest setup (Spec 10 section 2): ``run`` resolves the alpha, runs the prefix
    pre-check, evaluates the alpha and runs the ledger, through ``run_backtest``. A callable
    alpha runs only with ``check=False`` in ``config``, without the pre-check."""

    def __init__(
        self,
        profile: Profile = DEFAULT_PROFILE,
        config: _core.BacktestConfig | Config = None,
        risk: _core.RiskConfig | Config = None,
        instruments: str | Path | Mapping[str, Any] | None = None,
    ) -> None:
        _not_from_alpha("BacktestEngine()")
        self.profile = profile
        self.config = config
        self.risk = risk
        self.instruments = instruments

    def run(
        self, data: _core.DataFrame, alpha: Alpha, params: Mapping[str, Any] | None = None
    ) -> _core.BacktestResult:
        """Run one backtest of ``alpha`` on ``data``; nothing is stored. A callable ``alpha``
        gets ``params`` as keyword arguments."""
        _not_from_alpha("BacktestEngine.run()")
        spec = _callable(alpha, params, self.config)
        target, values = (alpha, params) if spec is None else (spec, None)
        with _home(data, self.profile) as (settings, profile_id):
            request = _request(profile_id, target, values, self.config, self.risk, self.instruments)
            if spec is not None:
                return cast(_core.BacktestResult, callable_run.backtest(settings, request, spec))
            results: dict[str, Any] = {}
            backtest_service.run_backtest(
                settings, cast(Store, None), {**request, "save": False}, results=results
            )
        return cast(_core.BacktestResult, results["main"])


def backtest(
    data: _core.DataFrame,
    alpha: Alpha,
    params: Mapping[str, Any] | None = None,
    profile: Profile = DEFAULT_PROFILE,
    config: _core.BacktestConfig | Config = None,
    risk: _core.RiskConfig | Config = None,
    instruments: str | Path | Mapping[str, Any] | None = None,
) -> _core.BacktestResult:
    """``BacktestEngine(profile, config, risk, instruments).run(data, alpha, params)``: ``alpha``
    is a registered name, an ``AlphaSpec``, a blend ``{name: weight}`` or a callable (run with
    ``check=False`` only, such as the blend ``combine_alphas`` returns)."""
    _not_from_alpha("backtest()")
    return BacktestEngine(profile, config, risk, instruments).run(data, alpha, params)


def backtest_book(
    config: Mapping[str, Any] | str | Path,
    *,
    progress: Callable[[str, float, str], None] | None = None,
) -> _core.BookResult:
    """Run a book (Spec 10 section 13) through ``run_book``; nothing is stored.

    ``config`` is the book mapping of section 13.2 (under a ``book`` key or not) or the path of a
    book YAML file. Its legs name datasets, profiles and alphas of the user's home. A refused
    book raises one :class:`ConfigError` that lists every problem in ``problems``. ``progress``
    is called with ``(stage, percent, label)``.
    """
    _not_from_alpha("backtest_book()")
    from vector_trading.services import book as book_service
    from vector_trading.services import book_run

    if isinstance(config, Mapping):
        mapping = book_service.mapping_of(config, "the book")
    else:
        file = Path(config).expanduser()
        if not file.is_file():
            raise ConfigError(f"book file '{file}' was not found.")
        mapping = book_service.parse_book_text(file.read_text("utf-8"), file.name)
    results: dict[str, Any] = {}
    book_run.run_book(
        load_settings(),
        cast(Store, None),
        mapping,
        progress=progress,
        save=False,
        results=results,
    )
    return cast(_core.BookResult, results["book"])


def _number(value: Any) -> str:
    return "null" if value is None else f"{value:.6g}"


def _table(header: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    lines = [header, *rows]
    padded = ("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in lines)
    return "\n".join(line.rstrip() for line in padded)


@dataclass(frozen=True)
class ComparisonResult:
    """Raw, risk-managed and benchmark backtests of one alpha on one panel (Spec 09 section 7).
    ``benchmark`` is ``None`` when the benchmark was ``none``."""

    alpha: str
    benchmark_name: str
    raw: _core.BacktestResult
    managed: _core.BacktestResult
    benchmark: _core.BacktestResult | None
    warnings: tuple[str, ...] = ()

    def table(self) -> str:
        """The metrics side by side, one row per metric."""
        variants = [("raw", self.raw), ("managed", self.managed)]
        if self.benchmark is not None:
            variants.append(("benchmark", self.benchmark))
        rows = [
            [key, *(_number(result.metrics.get(key)) for _, result in variants)]
            for key in self.raw.metrics
        ]
        return _table(["metric", *(name for name, _ in variants)], rows)


def compare(
    data: _core.DataFrame,
    alpha: Alpha,
    params: Mapping[str, Any] | None = None,
    *,
    benchmark: str | None = None,
    profile: Profile = DEFAULT_PROFILE,
    config: _core.BacktestConfig | Config = None,
    risk: _core.RiskConfig | Config = None,
    instruments: str | Path | Mapping[str, Any] | None = None,
) -> ComparisonResult:
    """Run ``alpha`` raw and managed, and the benchmark (``equal_weight``, ``buy_hold:SYMBOL``
    or ``none``; by default by the number of symbols), through ``compare_backtest``. A callable
    ``alpha`` runs only with ``check=False`` in ``config``."""
    _not_from_alpha("compare()")
    spec = _callable(alpha, params, config)
    target, values = (alpha, params) if spec is None else (spec, None)
    with _home(data, profile) as (settings, profile_id):
        request = _request(profile_id, target, values, config, risk, instruments)
        results: dict[str, Any] = {}
        out = compare_service.compare_backtest(
            settings, request, benchmark, results=results, spec=spec
        )
    return ComparisonResult(
        alpha=out["alpha"],
        benchmark_name=out["benchmark"],
        raw=results["raw"],
        managed=results["managed"],
        benchmark=results.get("benchmark"),
        warnings=tuple(out.get("warnings") or ()),
    )


def check_alpha(
    data: _core.DataFrame,
    alpha: Alpha,
    params: Mapping[str, Any] | None = None,
    *,
    samples: int = 30,
    full: bool = False,
    lookback: bool = True,
    max_lookback: int = 2048,
) -> check_service.CheckReport:
    """The prefix test and the lookback measurement of Spec 06, through ``run_check``."""
    _not_from_alpha("check_alpha()")
    options = {
        "samples": samples,
        "full": full,
        "lookback": lookback,
        "max_lookback": max_lookback,
    }
    with _home(data, DEFAULT_PROFILE) as (settings, profile_id):
        request = {**_request(profile_id, alpha, params, None, None, None), "check": options}
        return check_service.run_check(settings, request)


@dataclass(frozen=True)
class OptimizationResult:
    """A grid search (Spec 12 section 4): ``steps`` in rank order, ``best`` (the top eligible
    step or ``None``) and ``overfit`` (the indicators of section 3.1 and the run summary)."""

    alpha: str
    objective: str
    steps: list[dict[str, Any]]
    best: dict[str, Any] | None
    overfit: dict[str, Any]
    warnings: tuple[str, ...] = ()

    def ranking_table(self) -> str:
        """One row per step: rank, each parameter, the objective in train and test, trades."""
        names = sorted({name for step in self.steps for name in step["params"]})
        rows = [
            [
                "-" if step["rank"] is None else str(step["rank"]),
                *(str(step["params"].get(name)) for name in names),
                _number(step["train"]),
                _number(step["test"]),
                _number(step["trades"]),
                "yes" if step["eligible"] else "no",
            ]
            for step in self.steps
        ]
        return _table(["rank", *names, "train", "test", "trades", "eligible"], rows)

    def to_dict(self) -> dict[str, Any]:
        return {
            "alpha": self.alpha,
            "objective": self.objective,
            "steps": self.steps,
            "best": self.best,
            "overfit": self.overfit,
            "warnings": list(self.warnings),
        }


def _search(
    grid: Mapping[str, Any] | OptimizeConfig, text: str | None, options: dict[str, Any]
) -> OptimizeConfig:
    """The search of an ``optimize()`` call: ``grid`` itself when it is an ``OptimizeConfig``,
    whose options are then not given again as keywords."""
    if not isinstance(grid, OptimizeConfig):
        return OptimizeConfig(grid=grid, constraint=text, **options)
    given = {"constraint": text, **options}
    twice = [name for name, value in given.items() if value != OPTIMIZE_DEFAULTS[name]]
    if twice:
        raise ConfigError(
            f"give {', '.join(twice)} in the OptimizeConfig or as a keyword of optimize(), "
            "not both."
        )
    return grid


def optimize(
    data: _core.DataFrame,
    alpha: Alpha,
    grid: Mapping[str, Any] | OptimizeConfig,
    *,
    constraint: str | Callable[[dict[str, Any]], Any] | None = None,
    profile: Profile = DEFAULT_PROFILE,
    config: _core.BacktestConfig | Config = None,
    risk: _core.RiskConfig | Config = None,
    objective: str = "sharpe_ratio",
    min_trades: int = 10,
    test_frac: float = 0.3,
    test_start: str | None = None,
    no_split: bool = False,
    max_combos: int = 5000,
    top_k_artifacts: int = 5,
    jobs: int = 1,
    progress: Callable[[str, float, str], None] | None = None,
) -> OptimizationResult:
    """A grid search through ``run_optimization``. The run is stored in the temporary home and
    removed with it, so the user's database is not written. ``progress`` is called with
    ``(stage, percent, label)``.

    ``grid`` is a mapping of parameters to values, or an :class:`OptimizeConfig` that holds the
    grid and the options. ``constraint`` is an expression in text (Spec 12 section 2.2) or a
    callable that gets each combination as a dict of every parameter and keeps it when it
    answers true, after the text constraint of an ``OptimizeConfig``."""
    _not_from_alpha("optimize()")
    allow = None if constraint is None or isinstance(constraint, str) else constraint
    if allow is not None and not callable(allow):
        raise ConfigError(
            f"constraint must be an expression in text or a callable, got "
            f"{type(constraint).__name__}."
        )
    options = {
        "objective": objective,
        "min_trades": min_trades,
        "test_frac": test_frac,
        "test_start": test_start,
        "no_split": no_split,
        "max_combos": max_combos,
        "top_k_artifacts": top_k_artifacts,
    }
    text = constraint if isinstance(constraint, str) else None
    search = _search(grid, text, options)
    with _home(data, profile) as (settings, profile_id):
        request = {
            **_request(profile_id, alpha, None, config, risk, None),
            **search.to_dict(),
        }
        store = Store(settings.db_path)
        try:
            out = optimize_service.run_optimization(
                settings, store, request, progress=progress, jobs=jobs, allow=allow
            )
            steps: list[dict[str, Any]] = store.get_series(out["run_id"], "steps") or []
        finally:
            store.close()
    best = next((step for step in steps if step["eligible"]), None)
    return OptimizationResult(
        alpha=out["alpha"],
        objective=search.objective,
        steps=steps,
        best=best,
        overfit=out["summary"],
        warnings=tuple(out.get("warnings") or ()),
    )


class SnapshotStore(snapshot_api.SnapshotStore):
    """The run database (Spec 12 section 5.4): runs as :class:`RunRecord`, optimization steps as
    :class:`StepRecord`, listings as a :class:`Page`."""

    def __init__(self, path: str | Path) -> None:
        _not_from_alpha("SnapshotStore()")
        super().__init__(path)
