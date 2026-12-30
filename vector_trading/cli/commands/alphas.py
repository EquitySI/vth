"""``alphas`` (library of alpha files) and ``editor`` (language support), Spec 28 section 4.2."""

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import AlphaNotFoundError, ConfigError

alphas_app = typer.Typer(
    help="The alpha files: list, show, create, edit, lint.", no_args_is_help=True
)
editor_app = typer.Typer(help="Editor language support for alpha code.", no_args_is_help=True)


def _params(row: dict[str, Any]) -> str:
    return ", ".join(f"{p['name']}={p['default']!r}" for p in row.get("params", []))


def _weights(items: list[str]) -> dict[str, float]:
    """``alpha=weight`` options as a dict; a repeated alpha or a value that is no number fails."""
    out: dict[str, float] = {}
    for item in items:
        key, sep, value = item.rpartition("=")
        if not sep or not key:
            raise ConfigError(f"--weight takes alpha=weight, got {item!r}.")
        if key in out:
            raise ConfigError(f"--weight names {key} more than once.")
        try:
            out[key] = float(value)
        except ValueError:
            raise ConfigError(f"the weight of {key} must be a number, got {value!r}.") from None
    return out


def _universe_text(answer: dict[str, Any]) -> str:
    """What an alpha over a universe adds to a text answer: its currency and fitting profiles."""
    if "universe" not in answer:
        return ""
    fits = ", ".join(answer["profiles"]) or "none"
    return f"\ncurrency  {answer['currency'] or 'differs between the markets'}\nprofiles  {fits}"


def _saved_text(name: str, saved: dict[str, Any]) -> str:
    return f"Saved {name} ({saved.get('etag', '')})" + _universe_text(saved)


def _stored_source(env: Env, name: str, source_hash: str) -> dict[str, Any]:
    """One source of the store as ``vt.alphas.source.v1``; it is no file, so ``path`` is
    null."""
    from vector_trading.services import alpha_sources

    row = alpha_sources.get(env.settings.db_path, name, source_hash)
    if row is None:
        raise AlphaNotFoundError(
            f"the source store has no source {source_hash} of '{name}'. List them with: "
            f"vth alphas versions {name}."
        )
    return {"name": name, "source": row["source"], "path": None, "etag": source_hash}


def _portfolio_text(port: dict[str, Any]) -> str:
    stats = port["stats"]
    div = port["diversification"]
    rows = [
        {
            "alpha": r["alpha"],
            "weight": render.pct(r["weight"], signed=False),
            "days": r["days"],
            "total_return": render.pct(r["total_return"]),
            "sharpe": r["sharpe"],
            "vol": render.pct(r["vol"], signed=False),
            "mdd": render.pct(r["mdd"], signed=False),
        }
        for r in port["table"]
    ]
    combined = {
        "alpha": f"combined ({port['method']})",
        "weight": "100%",
        "days": stats["days"],
        "total_return": render.pct(stats["total_return"]),
        "sharpe": stats["sharpe"],
        "vol": render.pct(stats["vol"], signed=False),
        "mdd": render.pct(stats["mdd"], signed=False),
    }
    ratio = div["ratio"] if div["ratio"] is not None else f"- ({div['reason']})"
    return render.join(
        render.table(
            [combined, *rows],
            [
                ("alpha", "Alpha", "l"),
                ("weight", "Weight", "r"),
                ("days", "Days", "r"),
                ("total_return", "Return", "r"),
                ("sharpe", "Sharpe", "r"),
                ("vol", "Vol (yr)", "r"),
                ("mdd", "Max DD", "r"),
            ],
        ),
        render.record(
            [
                ("diversification ratio", ratio),
                ("ratio days (all alphas)", div["days"]),
                ("alphas a day", f"{min(port['alphas_per_day'])}..{max(port['alphas_per_day'])}"),
                ("rule", port["rule"]),
                ("turnover", port["turnover"]["reason"]),
            ]
        ),
        "\n".join(port["notes"]),
    )


def _person_turns_on(env: Env) -> None:
    """Refuse ``auto-eval on`` unless a person asks: typed on their own terminal
    (``runner._typed_local``), or the switch of the web or desktop app (a gateway call that is
    not from the phone). A bot, a chat turn's harness and every program that starts vth are
    refused; the phone, the Father and member bots never reach this command."""
    from vector_trading.cli import runner

    shared = env.shared
    if shared is not None and shared.extra.get("origin") == "local":
        return
    if shared is None and runner._typed_local(("on",)):
        return
    raise ConfigError(
        "only a person turns evaluation on: type vth alphas auto-eval on on your own terminal, "
        "or use the switch on the Alphas page. Bots, chat turns, the phone and programs that "
        "start vth cannot."
    )


def add(app: typer.Typer) -> None:
    from vector_trading.cli.commands import alphas_archive, alphas_setup

    app.add_typer(alphas_app, name="alphas")
    app.add_typer(editor_app, name="editor")
    alphas_setup.add(alphas_app)
    alphas_archive.add(alphas_app)

    @cmd(alphas_app, "list", "vt.alphas.list.v1", group="alphas")
    def alphas_list(env: Env) -> Result:
        """List the alphas with their parameters."""
        from vector_trading.services import alphas as alpha_service

        rows = alpha_service.list_all(env.settings)
        shown = [
            {
                "name": r["name"],
                "params": _params(r) if not r.get("error") else f"ERROR {r['error']}",
                "lookback": r.get("lookback"),
                "description": (r.get("description") or "").split("\n")[0][:60],
            }
            for r in rows
        ]
        text = render.table(
            shown,
            [
                ("name", "Name", "l"),
                ("params", "Parameters", "l"),
                ("lookback", "Lookback", "r"),
                ("description", "Description", "l"),
            ],
        )
        return Result("vt.alphas.list.v1", {"items": rows}, text)

    @cmd(alphas_app, "show", "vt.alphas.show.v1", group="alphas")
    def alphas_show(env: Env, name: str) -> Result:
        """Show one alpha: its parameters and where its file is."""
        from vector_trading.host import get_alpha
        from vector_trading.services import alphas as alpha_service
        from vector_trading.services import library
        from vector_trading.services import universe as universe_service

        src = alpha_service.read_source(env.settings, name)
        row = get_alpha(name).to_dict()
        universe = universe_service.of_recipe(row.get("data"))
        data = {**row, "path": src["path"], "etag": src["etag"], "universe": universe}
        data["owner"] = library.owner(env.settings, name)
        text = render.join(
            render.record(
                [
                    ("name", row["name"]),
                    ("file", src["path"]),
                    ("lookback", row.get("lookback")),
                    ("description", row.get("description")),
                ]
            ),
            "Parameters\n"
            + render.table(
                row.get("params", []),
                [("name", "Name", "l"), ("type", "Type", "l"), ("default", "Default", "r")],
            ),
        )
        return Result("vt.alphas.show.v1", data, text)

    @cmd(alphas_app, "source", "vt.alphas.source.v1", group="alphas")
    def alphas_source(
        env: Env,
        name: str,
        source_hash: Annotated[
            str | None,
            typer.Option("--hash", help="A stored source of the alpha (alphas versions)."),
        ] = None,
    ) -> Result:
        """Print the source code of an alpha."""
        from vector_trading.services import alphas as alpha_service

        if source_hash is None:
            src = alpha_service.read_source(env.settings, name)
        else:
            src = _stored_source(env, name, source_hash)
        return Result("vt.alphas.source.v1", src, src["source"].rstrip("\n"))

    @cmd(alphas_app, "versions", "vt.alphas.versions.v1", group="alphas")
    def alphas_versions(env: Env, name: str) -> Result:
        """The stored sources of an alpha, newest first."""
        from vector_trading.services import alpha_sources

        items = [
            {key: row[key] for key in ("source_hash", "first_saved", "origin")}
            for row in alpha_sources.versions(env.settings.db_path, name)
        ]
        if not items:
            raise AlphaNotFoundError(
                f"the source store has no source of '{name}'. Read the file once with: "
                f"vth alphas source {name}."
            )
        text = render.table(
            items,
            [("source_hash", "Hash", "l"), ("first_saved", "First saved", "l"),
             ("origin", "Origin", "l")],
        )  # fmt: skip
        return Result("vt.alphas.versions.v1", {"name": name, "items": items}, text)

    @cmd(alphas_app, "new", "vt.alphas.new.v1", group="alphas")
    def alphas_new(
        env: Env,
        name: Annotated[
            str | None, typer.Argument(help="Blank: a readable name is chosen.")
        ] = None,
        template: Annotated[
            str, typer.Option(help="blank, momentum, trend, mean_reversion or rank.")
        ] = "blank",
        description: Annotated[str | None, typer.Option()] = None,
        data: Annotated[str | None, typer.Option(help="Data recipe as JSON or @file.")] = None,
        show: Annotated[
            bool, typer.Option("--show", help="Print the source without creating.")
        ] = False,
    ) -> Result:
        """Create an alpha file from a template."""
        from vector_trading.services import alphas as alpha_service

        recipe = c.json_arg(env, data, "--data")
        if show:
            preview = alpha_service.preview(env.settings, name, template, recipe, description)
            return Result("vt.alphas.preview.v1", preview, preview["source"].rstrip("\n"))
        created = alpha_service.create(env.settings, name, template, recipe, description, env.actor)
        text = f"Created {created['name']} at {created['path']}"
        return Result("vt.alphas.new.v1", created, text + _universe_text(created))

    @cmd(alphas_app, "save", "vt.alphas.save.v1", group="alphas")
    def alphas_save(
        env: Env,
        name: str,
        file: Annotated[
            str | None, typer.Argument(help="Source file, or - for stdin; not with --data.")
        ] = None,
        if_match: Annotated[
            str | None, typer.Option(help="Refuse if the file changed (etag).")
        ] = None,
        data: Annotated[
            str | None,
            typer.Option(help="A universe as JSON or @file: rewrite only the data= of the alpha."),
        ] = None,
    ) -> Result:
        """Save the source of an alpha, or only its data= (a universe)."""
        from vector_trading.services import alphas as alpha_service

        if (file is None) == (data is None):
            raise typer.BadParameter("give a source file or --data, one of them.")
        if data is not None:
            saved = alpha_service.set_data(
                env.settings, name, c.json_arg(env, data, "--data"), if_match, env.actor
            )
            return Result("vt.alphas.save.v1", saved, _saved_text(name, saved))
        source = c.local_file_text(env, file or "", "alphas save")
        saved = alpha_service.save_source(env.settings, name, source, if_match, env.actor)
        return Result("vt.alphas.save.v1", saved, f"Saved {name} ({saved.get('etag', '')})")

    @cmd(alphas_app, "delete", "vt.alphas.delete.v1", group="alphas")
    def alphas_delete(env: Env, name: str) -> Result:
        """Delete an alpha file."""
        from vector_trading.services import alphas as alpha_service

        alpha_service.delete(env.settings, name)
        return Result("vt.alphas.delete.v1", {"deleted": name}, f"Deleted {name}")

    @cmd(alphas_app, "lint", "vt.alphas.lint.v1", group="alphas")
    def alphas_lint(
        env: Env, file: Annotated[str, typer.Argument(help="Alpha file, or - for stdin.")]
    ) -> Result:
        """Check alpha code without importing it."""
        from vector_trading.services import lint

        source = c.local_file_text(env, file, "alphas lint")
        diagnostics = lint.lint(source)
        rows = [
            d if isinstance(d, dict) else getattr(d, "__dict__", {"message": str(d)})
            for d in diagnostics
        ]
        text = render.table(
            rows,
            [
                ("line", "Line", "r"),
                ("column", "Col", "r"),
                ("severity", "Severity", "l"),
                ("code", "Code", "l"),
                ("message", "Message", "l"),
            ],
        )
        result = Result(
            "vt.alphas.lint.v1",
            {"ok": not rows, "diagnostics": rows},
            text if rows else "No problems found.",
        )
        result.exit_code = 1 if rows else 0
        return result

    @cmd(alphas_app, "validate", "vt.alphas.validate.v1", group="alphas")
    def alphas_validate(env: Env, name: str) -> Result:
        """Lint the stored source of an alpha."""
        from vector_trading.services import alphas as alpha_service
        from vector_trading.services import lint

        source = alpha_service.read_source(env.settings, name)["source"]
        diagnostics = [d if isinstance(d, dict) else d.__dict__ for d in lint.lint(source)]
        text = (
            render.table(
                diagnostics,
                [("line", "Line", "r"), ("severity", "Severity", "l"), ("message", "Message", "l")],
            )
            if diagnostics
            else "No problems found."
        )
        result = Result(
            "vt.alphas.validate.v1", {"ok": not diagnostics, "diagnostics": diagnostics}, text
        )
        result.exit_code = 1 if diagnostics else 0
        return result

    @cmd(alphas_app, "library", "vt.alphas.library.v1", group="alphas")
    def alphas_library(env: Env, since: c.Since = None, until: c.Until = None) -> Result:
        """Every alpha with its run counts and the metrics of its newest backtest."""
        from vector_trading.services import library

        low = c.created_bound(since, "--since") if since is not None else None
        high = c.created_bound(until, "--until", end=True) if until is not None else None
        rows = library.library(env.settings, env.store, low, high)
        shown = []
        for r in rows:
            m = r.get("metrics") or {}
            shown.append(
                {
                    "name": r["name"],
                    "runs": r.get("runs"),
                    "return": render.pct(m.get("total_return")) if m else "-",
                    "sharpe": m.get("sharpe_ratio"),
                    "drawdown": render.pct(m.get("max_drawdown"), signed=False) if m else "-",
                    "trades": m.get("trades"),
                }
            )
        text = render.table(
            shown,
            [
                ("name", "Alpha", "l"),
                ("runs", "Runs", "r"),
                ("return", "Return", "r"),
                ("sharpe", "Sharpe", "r"),
                ("drawdown", "Max DD", "r"),
                ("trades", "Trades", "r"),
            ],
        )
        data = {"since": low, "until": high, "items": rows}
        return Result("vt.alphas.library.v1", data, text)

    @cmd(alphas_app, "pool", "vt.alphas.pool.v1", group="alphas")
    def alphas_pool(
        env: Env,
        names: Annotated[list[str], typer.Argument(help="Alphas to compare.")],
        run: Annotated[
            list[str] | None, typer.Option("--run", help="alpha=run_id (repeat).")
        ] = None,
        no_suggest: Annotated[bool, typer.Option("--no-suggest")] = False,
        weights: Annotated[
            str | None,
            typer.Option(
                "--weights", help="equal, inverse_vol or custom: also combine the alphas."
            ),
        ] = None,
        weight: Annotated[
            list[str] | None,
            typer.Option("--weight", help="alpha=weight for --weights custom (repeat)."),
        ] = None,
    ) -> Result:
        """Compare alphas as a pool: correlation of daily returns and the equal-weight pool."""
        from vector_trading.services import pool

        runs = {}
        for item in run or []:
            key, _, value = item.partition("=")
            runs[key] = value
        custom = _weights(weight) if weight else None
        data = pool.build(
            env.store, names, runs or None, not no_suggest, weights=weights, custom=custom
        )
        members = data.get("members", [])
        text = render.join(
            render.table(
                members,
                [
                    ("alpha", "Alpha", "l"),
                    ("run", "Run", "l"),
                    ("days", "Days", "r"),
                    ("total_return", "Return", "r"),
                    ("sharpe", "Sharpe", "r"),
                    ("mean_abs_corr", "Mean |corr|", "r"),
                ],
            ),
            render.record(
                [(k, v) for k, v in (data.get("pool") or {}).items() if not isinstance(v, list)]
            ),
        )
        if "portfolio" in data:
            text = render.join(text, _portfolio_text(data["portfolio"]))
        return Result("vt.alphas.pool.v1", data, text)

    @cmd(alphas_app, "suggest-name", "vt.alphas.name.v1", group="alphas")
    def alphas_suggest(env: Env) -> Result:
        """A readable random alpha name that no alpha uses yet."""
        from vector_trading.services import alphas as alpha_service

        name = alpha_service.suggest_name(env.settings)
        return Result("vt.alphas.name.v1", {"name": name}, name)

    # -- evaluations of the alphas a chat turn changed (Spec 29 section 9) ---------------------

    @cmd(alphas_app, "evals", "vt.alphas.evals.v1", group="alphas")
    def alphas_evals(
        env: Env,
        session: Annotated[
            str | None, typer.Option("--session", help="Only this chat session.")
        ] = None,
        limit: Annotated[int, typer.Option("--limit", help="1 to 200 records.")] = 50,
    ) -> Result:
        """The evaluations of the alpha files chat turns changed, newest first."""
        from vector_trading.services.alpha_eval import store as evals
        from vector_trading.services.chat import get_db_path

        if not 1 <= limit <= 200:
            raise ConfigError(f"--limit must be from 1 to 200, got {limit}.")
        home = env.settings.home
        db = evals.EvalStore(get_db_path(home))
        db.mark_stale()
        rows = [evals.public(r) for r in db.rows(session_id=session, limit=limit)]
        on = evals.enabled(home)
        text = render.join(
            f"auto-eval  {'on' if on else 'off'}",
            render.table(
                rows,
                [
                    ("created_at", "Created (UTC)", "l"),
                    ("alpha", "Alpha", "l"),
                    ("file", "File", "l"),
                    ("change", "Change", "l"),
                    ("state", "State", "l"),
                    ("reason", "Reason", "l"),
                ],
            ),
        )
        return Result("vt.alphas.evals.v1", {"enabled": on, "evals": rows}, text)

    @cmd(alphas_app, "auto-eval", "vt.alphas.auto_eval.v1", group="alphas")
    def alphas_auto_eval(
        env: Env,
        state: Annotated[
            str | None, typer.Argument(help="on or off; blank shows the switch.")
        ] = None,
    ) -> Result:
        """Show or set the switch that evaluates the alphas a chat turn changed."""
        from vector_trading.services.alpha_eval import store as evals

        home = env.settings.home
        if state is not None:
            if state not in ("on", "off"):
                raise ConfigError(f"auto-eval takes on or off, got {state!r}.")
            if state == "on":
                _person_turns_on(env)
            evals.set_enabled(home, state == "on")
        on = evals.enabled(home)
        text = render.join(
            f"auto-eval  {'on' if on else 'off'}",
            "When on, the alpha code an AI changed in a chat turn runs as you, on this computer.",
        )
        return Result("vt.alphas.auto_eval.v1", {"enabled": on}, text)

    @cmd(alphas_app, "eval-run", "vt.alphas.eval_run.v1", group="alphas", gateway=False)
    def alphas_eval_run(
        env: Env, turn_id: Annotated[str, typer.Argument(help="The turn to evaluate.")]
    ) -> Result:
        """Evaluate the queued alphas of one chat turn (started by chat send)."""
        from vector_trading.services.alpha_eval.runner import run_turn

        data = run_turn(env.settings, turn_id)
        states = ", ".join(f"{k} {v}" for k, v in sorted(data.get("states", {}).items()))
        return Result("vt.alphas.eval_run.v1", data, f"{data['records']} records {states}".strip())

    @cmd(alphas_app, "eval-step", "vt.alphas.eval_step.v1", group="alphas", gateway=False)
    def alphas_eval_step(env: Env) -> Result:
        """Run one limited evaluation step in this home (started by eval-run)."""
        from vector_trading.cli import runner
        from vector_trading.services.alpha_eval.step import run_step

        def code_of(exc: BaseException) -> str:
            for base in type(exc).__mro__:
                if base.__name__ in runner.ERROR_CODES:
                    return runner.ERROR_CODES[base.__name__][0]
            return "INTERNAL"

        data = run_step(env.settings, code_of)
        return Result("vt.alphas.eval_step.v1", data, json.dumps(data, sort_keys=True))

    # -- editor --------------------------------------------------------------------------------

    def _source(env: Env, file: str) -> str:
        return c.local_file_text(env, file, env.command)

    @cmd(editor_app, "complete", "vt.editor.complete.v1", group="editor")
    def editor_complete(
        env: Env,
        file: Annotated[str, typer.Argument(help="Alpha file, or - for stdin.")],
        line: Annotated[int, typer.Option(help="1-based line.")],
        column: Annotated[int, typer.Option(help="0-based column.")],
        dataset: Annotated[
            str | None, typer.Option(help="Dataset whose columns complete df['...'].")
        ] = None,
    ) -> Result:
        """Completions at a position of alpha code."""
        from vector_trading.services import completion

        data = completion.complete(env.settings, _source(env, file), line, column, dataset)
        items = data.get("items", [])
        text = render.table(
            [
                {"label": i.get("label"), "kind": i.get("kind"), "detail": i.get("detail")}
                for i in items
            ],
            [("label", "Label", "l"), ("kind", "Kind", "l"), ("detail", "Detail", "l")],
        )
        return Result("vt.editor.complete.v1", data, text)

    @cmd(editor_app, "hover", "vt.editor.hover.v1", group="editor")
    def editor_hover(
        env: Env,
        file: Annotated[str, typer.Argument()],
        line: Annotated[int, typer.Option()],
        column: Annotated[int, typer.Option()],
    ) -> Result:
        """Documentation of the name at a position."""
        from vector_trading.services import completion

        data = completion.hover(_source(env, file), line, column)
        return Result("vt.editor.hover.v1", data, render.generic(data))

    @cmd(editor_app, "signature", "vt.editor.signature.v1", group="editor")
    def editor_signature(
        env: Env,
        file: Annotated[str, typer.Argument()],
        line: Annotated[int, typer.Option()],
        column: Annotated[int, typer.Option()],
    ) -> Result:
        """The signature of the call at a position."""
        from vector_trading.services import completion

        data = completion.signature(_source(env, file), line, column)
        return Result("vt.editor.signature.v1", data, render.generic(data))


_ = (Path, ConfigError)
