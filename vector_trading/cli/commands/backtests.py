"""``backtest``, ``check``, ``optimize`` and ``compare`` (Spec 28 section 4.2)."""

from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands import experiment as x
from vector_trading.cli.commands.dispatch_on import On, run_on
from vector_trading.cli.runner import EXIT_CHECK, EXIT_USER, Env, Result, cmd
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


def _experiment_text(
    env: Env, value: str, config: str | None, stdin_flags: dict[str, str | None]
) -> dict[str, Any]:
    """The experiment text of ``--experiment -``, after the conflict checks: they come before
    standard input is read, since it carries one value."""
    if value != "-":
        raise ConfigError(
            f"--experiment takes only - (the text on standard input), got {value!r}; give an "
            "experiment file as --config FILE"
        )
    if x.is_experiment_file(config):
        raise ConfigError(
            "--experiment - and an experiment file in --config cannot be given together; give "
            "one experiment."
        )
    taken = [flag for flag, v in {"--config": config, **stdin_flags}.items() if v == "-"]
    if taken:
        raise ConfigError(
            f"--experiment - and {taken[0]} - both read standard input, which carries one "
            "value; give one of them on standard input."
        )
    return x.load_experiment_text(env.stdin_text())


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


def refuse_with_strategy(given: dict[str, Any]) -> None:
    """A version pins its alphas, data, profile and settings: no option may change them."""
    named = [flag for flag, value in given.items() if value is not None and value != []]
    if named:
        raise ConfigError(f"--strategy cannot be used with {', '.join(named)}.")


def members_text(result: dict[str, Any]) -> str:
    """The members of a version's run, with what netting, costs and limits left."""
    table = render.table(
        [
            {
                "alpha": m["alpha"],
                "weight": render.pct(m["weight"], signed=False),
                "contribution": render.pct(m["contribution"]),
            }
            for m in result["members"]
        ],
        [("alpha", "Alpha", "l"), ("weight", "Weight", "r"), ("contribution", "Contribution", "r")],
    )
    rest = render.record([("netting, costs and limits", render.pct(result["residual"]))])
    return "Members\n" + table + "\n" + rest


def _book_mapping(env: Env, book: str | None, book_json: str | None) -> dict[str, Any]:
    """The book of ``--book FILE`` or ``--book-json JSON``; a file is read only on a command a
    person types on their own terminal (``-`` is standard input)."""
    from vector_trading.services import book as book_service

    if book is not None and book_json is not None:
        raise ConfigError("give the book once: --book FILE or --book-json JSON, not both.")
    if book is None and book_json is None:
        raise ConfigError("--validate checks a book: give --book FILE or --book-json JSON.")
    if book is not None:
        text = c.local_file_text(env, book, "--book")
        return book_service.parse_book_text(text, f"--book {book}")
    return book_service.mapping_of(c.json_arg(env, book_json, "--book-json"), "--book-json")


def _problems_text(problems: list[dict[str, str]]) -> str:
    if not problems:
        return "The book is valid: nothing was computed."
    lines = [f"The book has {len(problems)} problem{'s' if len(problems) != 1 else ''}:"]
    lines += [
        f"  - {p['field']}: {p['message']}" if p["field"] else f"  - {p['message']}"
        for p in problems
    ]
    return "\n".join(lines)


def book_text(result: dict[str, Any]) -> str:
    """The book line, then one line per leg, then the assumptions (Spec 10 section 13.6)."""
    from vector_trading.cli import metrics_line

    book = result["book"]
    rows = [
        {
            "leg": leg["id"],
            "kind": leg["kind"],
            "profile": leg["profile"],
            "weight": render.pct(leg["weight"], signed=False),
            "result": metrics_line.text(leg["metrics"]),
        }
        for leg in book["legs"]
    ]
    table = render.table(
        rows,
        [
            ("leg", "Leg", "l"),
            ("kind", "Kind", "l"),
            ("profile", "Profile", "l"),
            ("weight", "Weight", "r"),
            ("result", "Result", "l"),
        ],
    )
    head = render.record(
        [
            ("book", book["name"]),
            ("currency", book["currency"]),
            ("common_days", book["common_days"]),
            ("duration", f"{result['duration_ms']} ms"),
        ]
    )
    return render.join(
        head,
        "Book  " + metrics_line.text(book["metrics"]),
        "Legs\n" + table,
        "\n".join(["Assumptions", *result["assumptions"]]),
        f"run {result['run_id'] if result['saved'] else '(not saved)'}",
    )


def _book_backtest(
    env: Env,
    book: str | None,
    book_json: str | None,
    validate: bool,
    *,
    no_save: bool,
    rerun: bool,
    given: dict[str, Any],
) -> Result:
    """``backtest --book`` and ``--book-json``: check a book, or run it and store one run."""
    from vector_trading.services import book as book_service
    from vector_trading.services import book_run

    named = [flag for flag, value in given.items() if value is not None and value != []]
    if named:
        raise ConfigError(
            f"--book cannot be used with {', '.join(named)}: the book holds the profiles, "
            "datasets, alphas and settings."
        )
    mapping = _book_mapping(env, book, book_json)
    if validate:
        _prepared, problems = book_service.check(env.settings, mapping)
        data = {"ok": not problems, "problems": problems}
        return Result(
            book_service.CHECK_SCHEMA,
            data,
            _problems_text(problems),
            exit_code=EXIT_USER if problems else 0,
        )
    result = book_run.run_book(
        env.settings,
        env.store,
        mapping,
        cancel=env.cancel,
        progress=_progress(env),
        reuse=not rerun,
        save=not no_save,
    )
    _reuse_notice(env, result)
    data = {k: v for k, v in result.items() if k != "equity"}
    return Result("vt.backtest.v1", data, lambda: book_text(result))


def add(app: typer.Typer) -> None:
    @cmd(app, "backtest", "vt.backtest.v1", stream=True)
    def backtest(
        env: Env,
        alpha: c.Alpha = None,
        source: c.Source = None,
        dataset: c.Dataset = None,
        profile: Annotated[
            str | None,
            typer.Option("--profile", "-p", help="Market profile id (default: binance_spot)."),
        ] = None,
        param: c.Param = None,
        start: c.From = None,
        end: c.To = None,
        symbols: c.Symbols = None,
        interval: c.Interval = None,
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
        strategy: Annotated[
            str | None,
            typer.Option(
                "--strategy",
                help="A saved strategy version, NAME@V, on its own data and settings; "
                "takes --from, --to, --initial-cash.",
            ),
        ] = None,
        book: Annotated[
            str | None,
            typer.Option(
                "--book",
                help="Run a book of one or two legs from this YAML file (- is standard input); "
                "the file holds the profiles, datasets, alphas and settings.",
            ),
        ] = None,
        book_json: Annotated[
            str | None,
            typer.Option(
                "--book-json",
                help="The book as JSON (the mapping of the book file); @FILE or - reads it.",
            ),
        ] = None,
        validate: Annotated[
            bool,
            typer.Option(
                "--validate", help="With a book: check it and compute nothing; list its problems."
            ),
        ] = False,
        on: On = None,
    ) -> Result:
        """Run one backtest and store it."""
        from vector_trading.services import backtest as backtest_service

        if on is not None:
            return run_on(env, "backtest", on, locals())
        flags = {k: v for k, v in locals().items() if k in c._RISK_FLAGS}
        if book is not None or book_json is not None or validate:
            return _book_backtest(
                env,
                book,
                book_json,
                validate,
                no_save=no_save,
                rerun=rerun,
                given={
                    "--alpha": alpha,
                    "--source": source,
                    "--dataset": dataset,
                    "--profile": profile,
                    "--param": param,
                    "--from": start,
                    "--to": end,
                    "--symbols": symbols,
                    "--interval": interval,
                    "--config": config,
                    "--risk": risk,
                    "--sectors": sectors,
                    "--instruments": instruments,
                    "--initial-cash": initial_cash,
                    "--fill-at": fill_at,
                    "--slippage-bps": slippage_bps,
                    "--position-mode": position_mode,
                    "--combine": combine,
                    "--strategy": strategy,
                    "--no-check": no_check or None,
                    "--unsafe-imports": unsafe_imports or None,
                    **{f"--{k.replace('_', '-')}": v for k, v in flags.items()},
                },
            )
        weights = _combine_weights(combine, alpha, source, param, unsafe_imports)
        if weights is not None:
            from vector_trading.host.combine import label

            alpha = label(weights)
        if strategy is None:
            profile = profile or "binance_spot"
        else:
            refuse_with_strategy(
                {
                    "--alpha": alpha if weights is None else None,
                    "--source": source,
                    "--combine": combine,
                    "--dataset": dataset,
                    "--profile": profile,
                    "--param": param,
                    "--symbols": symbols,
                    "--interval": interval,
                    "--config": config,
                    "--risk": risk,
                    "--sectors": sectors,
                    "--instruments": instruments,
                    "--fill-at": fill_at,
                    "--slippage-bps": slippage_bps,
                    **{f"--{k.replace('_', '-')}": v for k, v in flags.items()},
                    "--unsafe-imports": unsafe_imports or None,
                }
            )
            alpha = strategy
        request = c.run_request(
            env,
            alpha=alpha,
            source=source,
            dataset=dataset,
            profile=profile or "",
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
            interval=interval,
        )
        if weights is not None:
            request["combine"] = weights
        if strategy is not None:
            request["strategy"] = strategy  # the service fills in what the version pins
        if no_check:
            request["config"]["check"] = False
        request["save"] = not no_save
        if strategy is None and not request.get("dataset"):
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
                members_text(result) if "members" in result else "",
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
        interval: c.Interval = None,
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
        no_check: Annotated[
            bool, typer.Option("--no-check", help="Skip the look-ahead pre-check.")
        ] = False,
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
            interval=interval,
        )
        if no_check:
            request["config"]["check"] = False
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
        interval: c.Interval = None,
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
            interval=interval,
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
        with check_service.run_hooks(env.cancel, None):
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
        text: str | None = None,
        interval: str | None = None,
    ) -> dict[str, Any]:
        """The optimize request: the experiment (a ``.yaml`` or ``.yml`` file named by
        ``--config``, or the text on standard input with ``--experiment -``) with the flags over
        it, then the defaults of Spec 13 section 4.4.
        ``walk`` holds the walk-forward flags given (``None`` values left out); with none given
        and no ``walk_forward`` in the file the request has no ``walk_forward`` key."""
        exp: dict[str, Any] = {}
        experiment: str | None = None
        if text is not None:
            exp = _experiment_text(
                env, text, config, {"--source": source, "--risk": risk, "--sectors": sectors}
            )
        elif x.is_experiment_file(config):
            experiment = str(config)
            x.refuse_unless_typed(experiment)
            exp = x.load_experiment_file(experiment)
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
            interval=interval,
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
        interval: c.Interval = None,
        config: Annotated[
            str | None,
            typer.Option(
                "--config",
                help="Experiment file (.yaml or .yml; flags override it), or the backtest "
                "config as JSON, @file or - (stdin).",
            ),
        ] = None,
        experiment: Annotated[
            str | None,
            typer.Option(
                "--experiment",
                help="Experiment YAML as text on standard input (-); the keys of an experiment "
                "file except source and instruments.",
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
        on: On = None,
    ) -> Result:
        """Sweep alpha parameters with a train/test split or walk-forward folds."""
        if on is not None:
            return run_on(env, "optimize", on, locals())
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
            experiment,
            interval=interval,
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
