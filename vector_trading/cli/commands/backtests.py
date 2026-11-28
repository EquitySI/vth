"""``backtest``, ``check``, ``optimize`` and ``compare`` (Spec 28 section 4.2)."""

import json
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


def _events_line(events: list[dict[str, Any]]) -> str:
    if not events:
        return ""
    stops = sum(1 for e in events if e.get("type") == "STOP")
    breakers = [e for e in events if e.get("type") == "BREAKER"]
    parts = [f"{stops} stop exits"] if stops else []
    for b in breakers:
        parts.append(f"{b['breaker']} at {b['datetime']} ({render.pct(b['value'], signed=False)})")
    return "Risk events: " + "; ".join(parts) if parts else ""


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
    ) -> Result:
        """Run one backtest and store it."""
        from vector_trading.services import backtest as backtest_service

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
            initial_cash=initial_cash,
            fill_at=fill_at,
            slippage_bps=slippage_bps,
            flags=flags,
        )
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

        return Result("vt.compare.v1", data, text)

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
        profile: str,
        grid: list[str] | None,
        constraint: str | None,
        objective: str,
        min_trades: int,
        test_frac: float,
        test_start: str | None,
        no_split: bool,
        max_combos: int,
        start: str | None,
        end: str | None,
        symbols: str | None,
        config: str | None,
        risk: str | None,
        sectors: str | None,
        flags: dict[str, Any],
    ) -> dict[str, Any]:
        request = c.run_request(
            env,
            alpha=alpha,
            source=source,
            dataset=dataset,
            profile=profile,
            param=None,
            start=start,
            end=end,
            symbols=symbols,
            config=config,
            risk=risk,
            sectors=sectors,
            flags=flags,
        )
        grid_spec: dict[str, Any] = {}
        for item in grid or []:
            key, sep, raw = item.partition("=")
            if not sep:
                raise ConfigError(
                    f"grid '{item}' must look like name=values. Example: fast=8..16:2."
                )
            raw = raw.strip()
            grid_spec[key.strip()] = json.loads(raw) if raw.startswith("[") else raw
        request.pop("params", None)
        request.update(
            grid=grid_spec,
            constraint=constraint,
            objective=objective,
            min_trades=min_trades,
            test_frac=test_frac,
            test_start=test_start,
            no_split=no_split,
            max_combos=max_combos,
        )
        return request

    @cmd(app, "optimize", "vt.optimize.v1", stream=True)
    def optimize(
        env: Env,
        alpha: c.Alpha = None,
        source: c.Source = None,
        dataset: c.Dataset = None,
        profile: c.Profile = "binance_spot",
        grid: Annotated[
            list[str] | None, typer.Option("--grid", "-g", help="name=8..16:2 or name=[1,2,3].")
        ] = None,
        constraint: Annotated[str | None, typer.Option(help="For example 'fast < slow'.")] = None,
        objective: Annotated[str, typer.Option(help="Metric to rank by.")] = "sharpe_ratio",
        min_trades: int = 0,
        test_frac: Annotated[float, typer.Option(help="Share of bars kept for testing.")] = 0.3,
        test_start: Annotated[str | None, typer.Option(help="Test period start.")] = None,
        no_split: Annotated[bool, typer.Option("--no-split", help="Rank on all bars.")] = False,
        max_combos: int = 5000,
        top: Annotated[int, typer.Option(help="Rows of the ranking to print.")] = 10,
        preview: Annotated[
            bool, typer.Option("--preview", help="Only count and sample the combinations.")
        ] = False,
        start: c.From = None,
        end: c.To = None,
        symbols: c.Symbols = None,
        config: c.Config = None,
        risk: c.RiskArg = None,
        sectors: c.Sectors = None,
        position_mode: c.PositionMode = None,
        max_gross_leverage: c.MaxGross = None,
        max_asset_weight: c.MaxAsset = None,
        stop_loss: c.StopLoss = None,
        take_profit: c.TakeProfit = None,
        trailing_stop: c.Trailing = None,
        stop_execution: c.StopExec = None,
        max_drawdown: c.MaxDd = None,
        rerun: Rerun = False,
    ) -> Result:
        """Sweep alpha parameters with a train/test split."""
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
            start,
            end,
            symbols,
            config,
            risk,
            sectors,
            flags,
        )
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
        )
        _reuse_notice(env, result)
        run_id = result["run_id"]
        steps = env.store.get_series(run_id, "steps") or []
        shown = sorted((s for s in steps if s.get("rank") is not None), key=lambda s: s["rank"])[
            : max(top, 1)
        ]
        data = {**{k: v for k, v in result.items() if k != "steps"}, "steps": shown}

        def text() -> str:
            summary = result["summary"]
            head = render.record(
                [
                    ("run", run_id),
                    ("alpha", result.get("alpha") or alpha),
                    ("objective", objective),
                    ("combinations", summary.get("combinations")),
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
                }
                for s in shown
            ]
            table = render.table(
                rows,
                [
                    ("rank", "Rank", "r"),
                    ("params", "Params", "l"),
                    ("train", "Train", "r"),
                    ("test", "Test", "r"),
                    ("trades", "Trades", "r"),
                ],
            )
            return render.join(
                head, table, render.warning(summary["warning"]) if summary.get("warning") else ""
            )

        return Result("vt.optimize.v1", data, text)
