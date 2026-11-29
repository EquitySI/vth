"""``backtest``, ``check``, ``optimize`` and ``compare`` (Spec 28 section 4.2)."""

from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import EXIT_CHECK, Env, Result, cmd
from vector_trading.errors import ConfigError


def _progress(env: Env) -> Any:
    def report(stage: str, percent: float, label: str) -> None:
        env.progress(stage, percent, label or stage)

    return report


def metrics_table(metrics: dict[str, Any]) -> str:
    """The scalar metrics as an aligned two-column block; fractions as percentages."""
    pairs: list[tuple[str, Any]] = []
    for key, value in metrics.items():
        if isinstance(value, dict | list):
            continue
        if key in c.PERCENT_METRICS and isinstance(value, int | float):
            pairs.append((key, render.pct(value, signed=key in c.SIGNED_METRICS)))
        else:
            pairs.append((key, value))
    return render.record(pairs)


Rerun = Annotated[
    bool, typer.Option("--rerun", help="Do not reuse an identical stored run; run it again.")
]


def _reuse_notice(env: Env, result: dict[str, Any]) -> None:
    if result.get("reused"):
        env.notice(f"reused run {result['run_id']} (identical inputs; --rerun runs it again)")
    elif result.get("not_reused"):
        env.notice(f"run {result['run_id']} is not reused next time: {result['not_reused']}")


EXPERIMENT_KEYS = (
    "alpha", "source", "data", "profile", "start", "end", "symbols", "objective",
    "min_trades", "test_frac", "test_start", "no_split", "max_combos", "top_k_artifacts",
    "jobs", "grid", "constraint", "backtest", "risk", "instruments", "walk_forward",
)  # fmt: skip
_TEXT = ("alpha", "source", "data", "profile", "objective", "constraint", "start", "end",
         "test_start", "instruments")  # fmt: skip
_WHOLE = ("min_trades", "max_combos", "top_k_artifacts", "jobs")
_SCALAR = (str, int, float, bool)


def _is_experiment(value: str | None) -> bool:
    """``--config`` of ``optimize`` names an experiment file when it is a ``.yaml`` or ``.yml``
    path; JSON, ``@file`` and ``-`` keep their meaning (the backtest config)."""
    return (
        value is not None
        and not value.startswith(("@", "{", "-"))
        and value.lower().endswith((".yaml", ".yml"))
    )


def _plain(value: Any) -> bool:
    """A value JSON can hold: text, numbers, booleans, null, lists and text-keyed mappings."""
    if value is None or isinstance(value, _SCALAR):
        return True
    if isinstance(value, list):
        return all(_plain(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _plain(v) for k, v in value.items())
    return False


def _value_problem(key: str, value: Any) -> str | None:
    """What is wrong with one key of the experiment file, or ``None``. ``null`` is the same as
    leaving the key out. The types are those the matching flag accepts."""
    if value is None:
        return None
    if key in _TEXT:
        return None if isinstance(value, str) else "must be text"
    if key in _WHOLE:
        whole = isinstance(value, int) and not isinstance(value, bool)
        return None if whole else "must be a whole number"
    if key == "test_frac":
        number = isinstance(value, int | float) and not isinstance(value, bool)
        return None if number else "must be a number"
    if key == "no_split":
        return None if isinstance(value, bool) else "must be true or false"
    if key == "symbols":
        listed = isinstance(value, list) and all(isinstance(v, str) for v in value)
        return None if isinstance(value, str) or listed else "must be a list of symbols or text"
    if key == "grid":
        if not isinstance(value, dict):
            return "must be a mapping of parameter names to values"
        for name, values in value.items():
            items = values if isinstance(values, list) else [values]
            if not isinstance(name, str) or not all(isinstance(v, _SCALAR) for v in items):
                return "must map each parameter name to a value, a list of values or a spec"
        return None
    if not isinstance(value, dict) or not _plain(value):
        return "must be a mapping of keys to text, numbers, booleans or lists"
    return None


def _local_experiment(path: str) -> None:
    """Refuse the experiment file ``path`` unless a person typed ``--config path`` on this
    terminal (runner's caller check, as for every file a caller names). The file is not touched
    first, so the error is the same whether it exists or not."""
    from vector_trading.cli import runner

    if runner._typed_local((path,)):
        return
    raise ConfigError(
        "--config: an experiment file is read only on a command a person types on their own "
        "terminal, as --config FILE, and so are the files it names (the experiment key "
        "'instruments' is read only when a person types --config FILE on their own terminal); "
        "the gateway, the server and its jobs, bots, the phone and programs that start vth "
        "cannot name a file here. Give the optimize options as flags and the backtest config "
        "as JSON text."
    )


def _experiment(path: str) -> dict[str, Any]:
    """The experiment file of Spec 12 section 2.4, read with the safe YAML loader. An unquoted
    date or timestamp stays the text written in the file, as the same value given by its flag."""
    import yaml

    class TextDates(yaml.SafeLoader):
        pass

    TextDates.yaml_implicit_resolvers = {
        first: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:timestamp"]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    try:
        loaded = yaml.load(Path(path).read_text(), Loader=TextDates)  # noqa: S506 - a SafeLoader
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"--config: cannot read the experiment file {path}: {exc}") from exc
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        raise ConfigError(f"--config: the experiment file {path} must be a mapping of keys.")
    unknown = sorted(str(k) for k in loaded if k not in EXPERIMENT_KEYS)
    if unknown:
        raise ConfigError(
            f"--config: the experiment file {path} has unknown keys {', '.join(unknown)}. "
            f"Use only {', '.join(EXPERIMENT_KEYS)}."
        )
    for key, value in loaded.items():
        problem = _value_problem(key, value)
        if problem:
            raise ConfigError(f"--config: '{key}' in {path} {problem}, got {value!r}.")
    return {k: v for k, v in loaded.items() if v is not None}


def _folds_text(walked: dict[str, Any]) -> str:
    """The walk-forward folds (Spec 12 section 3.2): each fold's choice and its out-of-sample
    objective, then the stability of the choice."""
    rows = [
        {
            "fold": f["fold"],
            "train": f"{f['train_start'][:16]} .. {f['train_end'][:16]}",
            "test": f"{f['test_start'][:16]} .. {f['test_end'][:16]}",
            "params": f["params"] if f["params"] is not None else "none eligible",
            "train_obj": f["train"],
            "test_obj": f["test"],
        }
        for f in walked["folds"]
    ]
    table = render.table(
        rows,
        [
            ("fold", "Fold", "r"),
            ("train", "Train", "l"),
            ("test", "Test", "l"),
            ("params", "Chosen params", "l"),
            ("train_obj", "Train", "r"),
            ("test_obj", "Test", "r"),
        ],
    )
    stability = render.record(
        [
            ("stability_score", walked.get("stability_score")),
            ("rank_stability", walked.get("rank_stability")),
            ("oos_total_return", walked.get("oos_total_return")),
            ("oos_max_drawdown", walked.get("oos_max_drawdown")),
            ("positive_test_folds", walked.get("positive_test_folds")),
        ]
    )
    return "Walk-forward folds\n" + table + "\n" + stability


def _csv_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        return ",".join(str(v) for v in value)
    return str(value)


def _events_line(events: list[dict[str, Any]]) -> str:
    if not events:
        return ""
    stops = sum(1 for e in events if e.get("type") == "STOP")
    breakers = [e for e in events if e.get("type") == "BREAKER"]
    parts = [f"{stops} stop exits"] if stops else []
    for b in breakers:
        parts.append(f"{b['breaker']} at {b['datetime']} ({render.pct(b['value'], signed=False)})")
    return "Risk events: " + "; ".join(parts) if parts else ""


def _combine_weights(
    combine: str | None,
    alpha: str | None,
    source: str | None,
    param: list[str] | None,
    unsafe: bool,
) -> dict[str, float] | None:
    """The weights of ``--combine`` (Spec 10 section 7), or ``None`` without it. A blend names
    registered alphas only, so it takes no other alpha, file, parameter or ``--unsafe-imports``."""
    if combine is None:
        return None
    from vector_trading.host import combine as blend

    for given, flag in ((alpha, "--alpha"), (source, "--source"), (param, "--param")):
        if given:
            raise ConfigError(f"--combine cannot be used with {flag}: it names the alphas itself.")
    if unsafe:
        raise ConfigError("--combine runs only alphas that pass the import check.")
    return blend.parse_combine(combine)


def add(app: typer.Typer) -> None:
    @cmd(app, "backtest", "vt.backtest.v1", stream=True)
    def backtest(
        env: Env,
        alpha: c.Alpha = None,
        source: c.Source = None,
        dataset: c.Dataset = None,
        profile: c.Profile = "binance_spot",
        param: c.Param = None,
        start: c.From = None,
        end: c.To = None,
        symbols: c.Symbols = None,
        config: c.Config = None,
        risk: c.RiskArg = None,
        sectors: c.Sectors = None,
        instruments: c.Instruments = None,
        initial_cash: c.InitialCash = None,
        fill_at: c.FillAt = None,
        slippage_bps: c.Slippage = None,
        position_mode: c.PositionMode = None,
        max_gross_leverage: c.MaxGross = None,
        max_asset_weight: c.MaxAsset = None,
        max_sector_weight: c.MaxSector = None,
        stop_loss: c.StopLoss = None,
        take_profit: c.TakeProfit = None,
        trailing_stop: c.Trailing = None,
        atr_stop: c.AtrStop = None,
        max_holding_bars: c.Holding = None,
        stop_cooldown_bars: c.Cooldown = None,
        stop_execution: c.StopExec = None,
        max_drawdown: c.MaxDd = None,
        daily_loss: c.DailyLoss = None,
        no_check: Annotated[
            bool, typer.Option("--no-check", help="Skip the look-ahead pre-check.")
        ] = False,
        no_save: Annotated[bool, typer.Option("--no-save", help="Do not store the run.")] = False,
        rerun: Rerun = False,
        unsafe_imports: c.UnsafeImports = False,
        combine: Annotated[
            str | None,
            typer.Option(
                "--combine",
                help="Blend registered alphas, each scaled to gross 1: name=weight,... "
                "(for example a=0.4,b=0.6).",
            ),
        ] = None,
    ) -> Result:
        """Run one backtest and store it."""
        from vector_trading.services import backtest as backtest_service

        flags = {k: v for k, v in locals().items() if k in c._RISK_FLAGS}
        weights = _combine_weights(combine, alpha, source, param, unsafe_imports)
        if weights is not None:
            from vector_trading.host.combine import label

            alpha = label(weights)
        request = c.run_request(
            env,
            alpha=alpha,
            source=source,
            dataset=dataset,
            profile=profile,
            param=param,
            start=start,
            end=end,
            symbols=symbols,
            config=config,
            risk=risk,
            sectors=sectors,
            initial_cash=initial_cash,
            fill_at=fill_at,
            slippage_bps=slippage_bps,
            flags=flags,
            instruments=instruments,
            unsafe=unsafe_imports,
        )
        if weights is not None:
            request["combine"] = weights
        if no_check:
            request["config"]["check"] = False
        request["save"] = not no_save
        if not request.get("dataset"):
            spec = backtest_service.resolve_alpha(env.settings, request)
            backtest_service.require_data(spec, request)
        result = backtest_service.run_backtest(
            env.settings,
            env.store,
            request,
            cancel=env.cancel,
            progress=_progress(env),
            reuse=not rerun,
        )
        _reuse_notice(env, result)
        events: list[dict[str, Any]] = result.get("events") or []
        data = {**{k: v for k, v in result.items() if k != "equity"}, "events": events}

        def text() -> str:
            head = render.record(
                [
                    ("alpha", result["alpha"]),
                    ("dataset", result["dataset"]),
                    ("profile", result["profile"]),
                    ("duration", f"{result['duration_ms']} ms"),
                ]
            )
            diag = result["diagnostics"]
            rules = render.record(
                [(k, v) for k, v in (diag.get("rule_counts") or {}).items() if k != "NONE"]
            )
            return render.join(
                head,
                "Metrics\n" + metrics_table(result["metrics"]),
                ("Rule counts\n" + rules) if rules else "",
                _events_line(events),
                "\n".join(["Assumptions", *result["assumptions"]]),
                f"run {result['run_id'] if result['saved'] else '(not saved)'}",
            )

        return Result("vt.backtest.v1", data, text)

    @cmd(app, "compare", "vt.compare.v1", stream=True)
    def compare(
        env: Env,
        alpha: c.Alpha = None,
        source: c.Source = None,
        dataset: c.Dataset = None,
        profile: c.Profile = "binance_spot",
        param: c.Param = None,
        start: c.From = None,
        end: c.To = None,
        symbols: c.Symbols = None,
        config: c.Config = None,
        risk: c.RiskArg = None,
        sectors: c.Sectors = None,
        instruments: c.Instruments = None,
        position_mode: c.PositionMode = None,
        max_gross_leverage: c.MaxGross = None,
        max_asset_weight: c.MaxAsset = None,
        max_sector_weight: c.MaxSector = None,
        stop_loss: c.StopLoss = None,
        take_profit: c.TakeProfit = None,
        trailing_stop: c.Trailing = None,
        atr_stop: c.AtrStop = None,
        max_holding_bars: c.Holding = None,
        stop_cooldown_bars: c.Cooldown = None,
        stop_execution: c.StopExec = None,
        max_drawdown: c.MaxDd = None,
        daily_loss: c.DailyLoss = None,
        benchmark: Annotated[
            str | None, typer.Option(help="equal_weight, buy_hold:SYMBOL or none.")
        ] = None,
    ) -> Result:
        """Run the alpha raw and with its risk controls, next to a benchmark."""
        from vector_trading.services import compare as compare_service

        flags = {k: v for k, v in locals().items() if k in c._RISK_FLAGS}
        request = c.run_request(
            env,
            alpha=alpha,
            source=source,
            dataset=dataset,
            profile=profile,
            param=param,
            start=start,
            end=end,
            symbols=symbols,
            config=config,
            risk=risk,
            sectors=sectors,
            flags=flags,
            instruments=instruments,
        )
        data = compare_service.compare_backtest(
            env.settings,
            request,
            benchmark,
            cancel=env.cancel,
            progress=_progress(env),
            store=env.store,
        )

        def text() -> str:
            variants = data["variants"]
            keys = ["total_return", "cagr", "sharpe_ratio", "max_drawdown", "trades"]
            rows = []
            for key in keys:
                row: dict[str, Any] = {"metric": key}
                for name, body in variants.items():
                    value = body["metrics"].get(key)
                    row[name] = (
                        render.pct(value)
                        if key in c.PERCENT_METRICS and isinstance(value, int | float)
                        else value
                    )
                rows.append(row)
            columns = [("metric", "Metric", "l")] + [(n, n, "r") for n in variants]
            head = render.record(
                [
                    ("alpha", data["alpha"]),
                    ("dataset", data["dataset"]),
                    ("benchmark", data["benchmark"]),
                ]
            )
            return render.join(head, render.table(rows, columns), f"run {data['run_id']}")

        return Result("vt.compare.v1", data, text, warnings=list(data.get("warnings") or []))

    @cmd(app, "check", "vt.check.v1", stream=True)
    def check(
        env: Env,
        alpha: c.Alpha = None,
        source: c.Source = None,
        dataset: c.Dataset = None,
        param: c.Param = None,
        start: c.From = None,
        end: c.To = None,
        symbols: c.Symbols = None,
        samples: Annotated[
            int, typer.Option("--samples", help="Bar times for the prefix test.")
        ] = 30,
        full: Annotated[bool, typer.Option("--full", help="Test every bar time.")] = False,
        max_lookback: Annotated[
            int, typer.Option("--max-lookback", help="Largest lookback window to try.")
        ] = 2048,
        no_lookback: Annotated[
            bool, typer.Option("--no-lookback", help="Prefix test only.")
        ] = False,
        atol: Annotated[float, typer.Option("--atol", help="Absolute tolerance.")] = 1e-9,
        rtol: Annotated[float, typer.Option("--rtol", help="Relative tolerance.")] = 1e-6,
        unsafe_imports: c.UnsafeImports = False,
    ) -> Result:
        """Prefix test and lookback measurement (Spec 06): exit 3 unless the report is ok."""
        from vector_trading.services import check as check_service

        request = c.run_request(
            env,
            alpha=alpha,
            source=source,
            dataset=dataset,
            profile="binance_spot",
            param=param,
            start=start,
            end=end,
            symbols=symbols,
            config=None,
            risk=None,
            sectors=None,
            unsafe=unsafe_imports,
        )
        request["check"] = {
            "samples": samples,
            "full": full,
            "lookback": not no_lookback,
            "max_lookback": max_lookback,
            "atol": atol,
            "rtol": rtol,
        }
        env.progress("check", 10.0, alpha or "editor")
        report = check_service.check_alpha(env.settings, request)
        # The report's own "ok" (prefix PASS, lookback not DECLARED_TOO_SMALL) replaces "causal".
        data = {"ok": report["causal"], **report}

        def text() -> str:
            declared = report["lookback_declared"]
            lookback = report["lookback_status"]
            if report["lookback_measured"] is not None:
                lookback += f", measured {report['lookback_measured']} bars"
            head = render.record(
                [
                    ("alpha", report["alpha"]),
                    ("parameters", report["params"]),
                    ("data fingerprint", report["data_fingerprint"]),
                    (
                        "prefix test",
                        f"{report['prefix_status']} ({report['prefix_bars_tested']} bars tested)",
                    ),
                    ("lookback", f"{lookback} (declared: {render.cell(declared)})"),
                    ("worst difference", report["worst_difference"]),
                    ("one alpha evaluation", f"{report['alpha_eval_seconds']:.3f}s"),
                ]
            )
            mismatches = ""
            if report["prefix_mismatches"]:
                mismatches = render.table(
                    report["prefix_mismatches"],
                    [
                        ("datetime", "Time", "l"),
                        ("symbol", "Symbol", "l"),
                        ("full_value", "Full value", "r"),
                        ("prefix_value", "Prefix value", "r"),
                    ],
                )
            verdict = "Result: ok" if data["ok"] else "Result: failed"
            return render.join(head, report["message"], mismatches, verdict)

        result = Result("vt.check.v1", data, text)
        if not data["ok"]:
            result.exit_code = EXIT_CHECK
        return result

    def _opt_request(
        env: Env,
        alpha: str | None,
        source: str | None,
        dataset: str | None,
        profile: str | None,
        grid: list[str] | None,
        constraint: str | None,
        objective: str | None,
        min_trades: int | None,
        test_frac: float | None,
        test_start: str | None,
        no_split: bool,
        max_combos: int | None,
        top_k_artifacts: int | None,
        jobs: int | None,
        start: str | None,
        end: str | None,
        symbols: str | None,
        config: str | None,
        risk: str | None,
        sectors: str | None,
        flags: dict[str, Any],
        instruments: str | None = None,
        unsafe: bool = False,
        walk: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The optimize request: the experiment file (when ``--config`` names a ``.yaml`` or
        ``.yml`` file) with the flags over it, then the defaults of Spec 13 section 4.4.
        ``walk`` holds the walk-forward flags given (``None`` values left out); with none given
        and no ``walk_forward`` in the file the request has no ``walk_forward`` key."""
        exp: dict[str, Any] = {}
        experiment: str | None = None
        if _is_experiment(config):
            experiment = str(config)
            _local_experiment(experiment)
            exp = _experiment(experiment)
            config = None

        def pick(flag: Any, name: str, default: Any = None) -> Any:
            return flag if flag is not None else exp.get(name, default)

        listed = exp.get("symbols")
        request = c.run_request(
            env,
            alpha=pick(alpha, "alpha"),
            source=pick(source, "source"),
            dataset=pick(dataset, "data"),
            profile=pick(profile, "profile", "binance_spot"),
            param=None,
            start=pick(start, "start"),
            end=pick(end, "end"),
            symbols=symbols if symbols is not None else _csv_text(listed),
            config=config,
            risk=risk,
            sectors=sectors,
            flags=flags,
            instruments=pick(instruments, "instruments"),
            instruments_from=experiment if instruments is None else None,
            source_from=experiment if source is None else None,
            unsafe=unsafe,
        )
        request["config"] = {**exp.get("backtest", {}), **request["config"]}
        request["risk"] = {**exp.get("risk", {}), **request["risk"]}
        grid_spec: dict[str, Any] = dict(exp.get("grid", {}))
        for item in grid or []:
            key, sep, raw = item.partition("=")
            if not sep:
                raise ConfigError(
                    f"grid '{item}' must look like name=values. Example: fast=8..16:2."
                )
            grid_spec[key.strip()] = raw.strip()
        request.pop("params", None)
        request.update(
            grid=grid_spec,
            constraint=pick(constraint, "constraint"),
            objective=pick(objective, "objective", "sharpe_ratio"),
            min_trades=pick(min_trades, "min_trades", 10),
            test_frac=pick(test_frac, "test_frac", 0.3),
            test_start=pick(test_start, "test_start"),
            no_split=no_split or bool(exp.get("no_split", False)),
            max_combos=pick(max_combos, "max_combos", 5000),
            top_k_artifacts=pick(top_k_artifacts, "top_k_artifacts", 5),
            jobs=pick(jobs, "jobs", 1),
        )
        given = {k: v for k, v in (walk or {}).items() if v is not None}
        if given or exp.get("walk_forward") is not None:
            if "mode" not in given and exp.get("walk_forward") is None:
                raise ConfigError(
                    "--window-bars, --step-bars and --embargo-bars need --walk-forward rolling "
                    "or --walk-forward expanding."
                )
            request["walk_forward"] = {**(exp.get("walk_forward") or {}), **given}
        return request

    @cmd(app, "optimize", "vt.optimize.v1", stream=True)
    def optimize(
        env: Env,
        alpha: c.Alpha = None,
        source: c.Source = None,
        dataset: c.Dataset = None,
        profile: Annotated[
            str | None,
            typer.Option("--profile", "-p", help="Market profile id (default binance_spot)."),
        ] = None,
        grid: Annotated[
            list[str] | None,
            typer.Option("--grid", "-g", help="name=8..16:2, name=[1,2,3] or name=[a,b]."),
        ] = None,
        constraint: Annotated[str | None, typer.Option(help="For example 'fast < slow'.")] = None,
        objective: Annotated[
            str | None,
            typer.Option(help="Metric to rank by: any key of vth metrics list (sharpe_ratio)."),
        ] = None,
        min_trades: Annotated[
            int | None,
            typer.Option(help="Fewest training fills of an eligible step (default 10)."),
        ] = None,
        test_frac: Annotated[
            float | None, typer.Option(help="Share of bars kept for testing (default 0.3).")
        ] = None,
        test_start: Annotated[str | None, typer.Option(help="Test period start.")] = None,
        no_split: Annotated[bool, typer.Option("--no-split", help="Rank on all bars.")] = False,
        max_combos: Annotated[
            int | None, typer.Option(help="Most combinations to run (default 5000).")
        ] = None,
        top_k_artifacts: Annotated[
            int | None,
            typer.Option(help="Top steps whose equity and trades are stored (default 5)."),
        ] = None,
        jobs: Annotated[
            int | None,
            typer.Option(
                "--jobs",
                "-j",
                help="Combinations run at once, on threads (default 1, at most VT_MAX_JOBS).",
            ),
        ] = None,
        walk_forward: Annotated[
            str | None,
            typer.Option(
                "--walk-forward",
                help="Walk-forward folds instead of one split: rolling or expanding training "
                "windows.",
            ),
        ] = None,
        window_bars: Annotated[
            int | None,
            typer.Option(help="Walk-forward: bars of each training window (at least 10)."),
        ] = None,
        step_bars: Annotated[
            int | None,
            typer.Option(help="Walk-forward: bars of each test fold; folds move on by this."),
        ] = None,
        embargo_bars: Annotated[
            int | None,
            typer.Option(help="Walk-forward: bars skipped between training and test (0)."),
        ] = None,
        top: Annotated[int, typer.Option(help="Rows of the ranking to print.")] = 10,
        preview: Annotated[
            bool, typer.Option("--preview", help="Only count and sample the combinations.")
        ] = False,
        start: c.From = None,
        end: c.To = None,
        symbols: c.Symbols = None,
        config: Annotated[
            str | None,
            typer.Option(
                "--config",
                help="Experiment file (.yaml or .yml; flags override it), or the backtest "
                "config as JSON, @file or - (stdin).",
            ),
        ] = None,
        risk: c.RiskArg = None,
        sectors: c.Sectors = None,
        instruments: c.Instruments = None,
        position_mode: c.PositionMode = None,
        max_gross_leverage: c.MaxGross = None,
        max_asset_weight: c.MaxAsset = None,
        stop_loss: c.StopLoss = None,
        take_profit: c.TakeProfit = None,
        trailing_stop: c.Trailing = None,
        stop_execution: c.StopExec = None,
        max_drawdown: c.MaxDd = None,
        rerun: Rerun = False,
        unsafe_imports: c.UnsafeImports = False,
    ) -> Result:
        """Sweep alpha parameters with a train/test split or walk-forward folds."""
        from vector_trading.services import backtest as backtest_service
        from vector_trading.services import optimize as optimize_service
        from vector_trading.services.store import new_run_id

        flags = {k: v for k, v in locals().items() if k in c._RISK_FLAGS}
        request = _opt_request(
            env,
            alpha,
            source,
            dataset,
            profile,
            grid,
            constraint,
            objective,
            min_trades,
            test_frac,
            test_start,
            no_split,
            max_combos,
            top_k_artifacts,
            jobs,
            start,
            end,
            symbols,
            config,
            risk,
            sectors,
            flags,
            instruments,
            unsafe_imports,
            {
                "mode": walk_forward,
                "window_bars": window_bars,
                "step_bars": step_bars,
                "embargo_bars": embargo_bars,
            },
        )
        threads = request.pop("jobs")
        if preview:
            sample = optimize_service.preview(env.settings, request)
            preview_text = render.join(
                render.record(
                    [
                        ("alpha", sample["alpha"]),
                        ("combinations", sample["combinations"]),
                        ("problem", sample.get("problem")),
                    ]
                ),
                render.table(
                    sample["sample"],
                    [(k, k, "r") for k in (sample["sample"][0] if sample["sample"] else {})],
                ),
            )
            return Result("vt.optimize.preview.v1", sample, preview_text)
        if not request.get("dataset"):
            backtest_service.require_data(
                backtest_service.resolve_alpha(env.settings, request), request
            )
        result = optimize_service.run_optimization(
            env.settings,
            env.store,
            request,
            cancel=env.cancel,
            progress=_progress(env),
            run_id=new_run_id(),
            reuse=not rerun,
            jobs=threads,
        )
        _reuse_notice(env, result)
        run_id = result["run_id"]
        summary = result["summary"]
        steps = env.store.get_series(run_id, "steps") or []
        shown = sorted((s for s in steps if s.get("rank") is not None), key=lambda s: s["rank"])[
            : max(top, 1)
        ]
        failed = [
            {"index": s["index"], "params": s["params"], "error": s["error"]}
            for s in steps
            if s.get("error")
        ]
        label = summary.get("label")
        data = {
            **{k: v for k, v in result.items() if k != "steps"},
            "objective": summary.get("objective"),
            "in_sample_only": bool(summary.get("in_sample_only")),
            "label": label,
            "steps": shown,
            "failed": failed,
        }

        walked = summary.get("walk_forward")

        def text() -> str:
            split = label if label else f"train/test, test from {summary.get('split_time')}"
            if walked:
                split = (
                    f"walk-forward {walked['mode']}, {len(walked['folds'])} folds, "
                    f"out of sample from {walked['oos_start']}"
                )
            head = render.record(
                [
                    ("run", run_id),
                    ("alpha", result.get("alpha")),
                    ("objective", summary.get("objective")),
                    ("split", split),
                    ("combinations", summary.get("combinations")),
                    ("eligible", summary.get("eligible")),
                    ("best_params", result["best_params"]),
                    ("rank_correlation", summary.get("rank_correlation")),
                ]
            )
            rows = [
                {
                    "rank": s["rank"],
                    "params": s["params"],
                    "train": s.get("train"),
                    "test": s.get("test"),
                    "trades": s.get("trades"),
                    "eligible": "yes" if s.get("eligible") else "no",
                }
                for s in shown
            ]
            columns = [
                ("rank", "Rank", "r"),
                ("params", "Params", "l"),
                ("train", "Train", "r"),
                ("test", "Test", "r"),
                ("trades", "Trades", "r"),
                ("eligible", "Eligible", "l"),
            ]
            if label:
                columns = [col for col in columns if col[0] != "test"]
            title = f"Ranking (top {len(shown)}{', ' + label if label else ''})"
            errors = ""
            if failed:
                errors = "Failed combinations\n" + render.table(
                    failed,
                    [("index", "Step", "r"), ("params", "Params", "l"), ("error", "Error", "l")],
                )
            if walked:
                title = f"Ranking of the last training window (top {len(shown)})"
                columns = [col for col in columns if col[0] != "test"]
            return render.join(
                head,
                _folds_text(walked) if walked else "",
                title + "\n" + render.table(rows, columns),
                errors,
                render.warning(summary["warning"]) if summary.get("warning") else "",
            )

        warnings = list(result.get("warnings") or [])
        capped = optimize_service.effective_jobs(env.settings, threads)
        if capped < threads:
            warnings.append(
                f"--jobs {threads} is above VT_MAX_JOBS={env.settings.max_jobs}: the sweep runs "
                f"on {capped} threads."
            )
        return Result("vt.optimize.v1", data, text, warnings=warnings)
