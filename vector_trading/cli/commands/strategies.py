"""``strategies``: several alphas traded as one, with numbered versions (Spec 40 section 11)."""

import getpass
import shlex
from collections.abc import Mapping
from typing import Annotated, Any

import typer

from vector_trading.cli import metrics_line, render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd

strategies_app = typer.Typer(
    help="Strategies: fit several alphas, save versions, compare them.", no_args_is_help=True
)

#: The key of a ``--file`` request (Spec 40 section 11.2).
FILE_KEY = "strategy_fit"

_RUN = Annotated[str, typer.Argument(help="A fit run id.")]


def actor(env: Env) -> str:
    """Who did it: the client and the operating-system user, such as ``web:trader``."""
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = "unknown"
    return f"{'web' if env.call.capture else 'terminal'}:{user}"


def _progress(env: Env) -> Any:
    def report(stage: str, percent: float, label: str) -> None:
        env.progress(stage, percent, label or stage)

    return report


def _request(env: Env, file: str | None, request_json: str | None) -> dict[str, Any]:
    """The fit request of ``--file`` (YAML under ``strategy_fit``) or ``--request-json``."""
    from vector_trading.services.strategies.errors import invalid

    if (file is None) == (request_json is None):
        raise invalid([("request", "give one of --file or --request-json.")])
    if request_json is not None:
        loaded = c.json_arg(env, request_json, "--request-json")
    else:
        import yaml

        try:
            document = yaml.safe_load(c.local_file_text(env, str(file), "--file"))
        except yaml.YAMLError as exc:
            raise invalid([("--file", f"is not YAML: {exc}")]) from exc
        if not isinstance(document, Mapping) or FILE_KEY not in document:
            raise invalid([("--file", f"has no '{FILE_KEY}' key.")])
        loaded = document[FILE_KEY]
    if not isinstance(loaded, Mapping):
        raise invalid([("request", "must be a mapping of the fit's settings.")])
    return dict(loaded)


def _percent(value: Any) -> str:
    return render.pct(value, signed=False) if isinstance(value, int | float) else "-"


def _blocks_text(metrics: Mapping[str, Mapping[str, Any]]) -> str:
    """The metric blocks on aligned lines."""
    return render.table(
        [
            {"block": name.replace("_", " "), "line": metrics_line.text(block)}
            for name, block in metrics.items()
        ],
        [("block", "Block", "l"), ("line", "Metrics", "l")],
    )


def _warnings_text(warnings: list[Mapping[str, Any]]) -> str:
    if not warnings:
        return ""
    return "Warnings\n" + "\n".join(
        f"  {w['severity']:<7}  {w['code']}: {w['message']}" for w in warnings
    )


def _periods_text(periods: Mapping[str, Any]) -> str:
    pairs = []
    for name in ("unused", "oos", "holdout", "next"):
        found = periods.get(name)
        if found:
            pairs.append((name, f"{found['start']} to {found['end']} ({found['days']} days)"))
    pairs.append(("refit_due", periods["refit_due"]))
    return render.record(pairs)


def fit_text(document: Mapping[str, Any]) -> str:
    """A fit as text: its periods, the three blocks, the members and the warnings."""
    head = render.record([("run", document["run"]), ("dataset", document["data"]["dataset"])])
    blocks = [head, _periods_text(document["periods"])]
    if document["next"] is None:
        blocks.append(
            render.table(
                document["candidates"],
                [
                    ("alpha", "Alpha", "l"),
                    ("next", "Outcome", "l"),
                    ("duplicate_of", "Duplicate of", "l"),
                    ("train_sharpe", "Sharpe", "r"),
                    ("days", "Days", "r"),
                ],
            )
        )
    else:
        blocks.append(_blocks_text(document["metrics"]))
        contributions = {m["alpha"]: m["contribution"] for m in document["members"]}
        rows = [
            {
                "alpha": m["alpha"],
                "weight": _percent(m["weight"]),
                "risk_share": _percent(m["risk_share"]),
                "contribution": _percent(contributions.get(m["alpha"])),
            }
            for m in document["next"]["members"]
        ]
        blocks.append(
            render.table(
                rows,
                [
                    ("alpha", "Member", "l"),
                    ("weight", "Weight", "r"),
                    ("risk_share", "Risk share", "r"),
                    ("contribution", "Contribution", "r"),
                ],
            )
        )
        blocks.append(render.record([("residual", _percent(document["residual"]))]))
    reproduced = document["reproduced"]
    if reproduced is not None:
        lines = ["reproduced" if reproduced["ok"] else "not reproduced"]
        lines += [f"  {line}" for line in reproduced["differences"]]
        blocks.append("\n".join(lines))
    blocks.append(_warnings_text(document["warnings"]))
    return render.join(*blocks)


def _holdout_text(document: Mapping[str, Any]) -> str:
    return render.join(
        render.record(
            [
                ("run", document["run"]),
                ("fit_run", document["fit_run"]),
                ("look", document["look"]["number"]),
                ("period", f"{document['period']['start']} to {document['period']['end']}"),
            ]
        ),
        _blocks_text(document["metrics"]),
        _warnings_text(document["warnings"]),
    )


def _version_text(document: Mapping[str, Any]) -> str:
    rows = [{**m, "weight": _percent(m["weight"])} for m in document["members"]]
    return render.join(
        render.record(
            [
                ("version", f"{document['strategy']}@{document['version']}"),
                ("created", document["created"]),
                ("created_by", document["created_by"]),
                ("note", document["note"]),
                ("fit_run", document["fit_run"]),
                ("refit_of", document["refit_of"]),
                ("refit_due", document["windows"]["refit_due"]),
            ]
        ),
        render.table(
            rows,
            [("alpha", "Member", "l"), ("weight", "Weight", "r"), ("source_hash", "Source", "l")],
        ),
        _blocks_text(document["metrics"]),
        _warnings_text(document["warnings"]),
    )


def _followed(choice: Mapping[str, Any] | None) -> str:
    """The execution profile of an assignment as its text shows it; nothing without one."""
    if choice is None:
        return ""
    version = choice.get("version")
    return f"{choice['id']}@{version}" if version else str(choice["id"])


def _profile_text(block: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    """The profile that would count after the change, and what is wrong with it."""
    if block is None:
        return []
    origin = f"of the {block['from']}"
    found = [("execution profile", f"{_followed(block)} ({origin})")]
    if problem := block["problem"]:
        found.append(("problem", f"{problem['code']}: {problem['message']}"))
        if problem["command"]:
            found.append(("run", problem["command"]))
    return found


def _assign_text(document: Mapping[str, Any], again: str) -> str:
    """A preview or a confirmed change as text: the change, the gates, the orders and what to
    do next. ``again`` is the command that confirms it."""

    def name(ref: Mapping[str, Any] | None) -> str:
        if ref is None:
            return "no version"
        mode = "" if ref["run_mode"] is None else f" {ref['run_mode']}"
        picked = "" if ref["symbols"] is None else f" with {', '.join(ref['symbols'])}"
        if profile := _followed(ref.get("execution_profile")):
            picked += f", execution profile {profile}"
        return f"{ref['strategy']}@{ref['version']}{mode}{picked}"

    head = render.record(
        [
            ("account", f"{document['account']} ({document['environment']})"),
            ("change", f"{document['action']}: {name(document['from'])} -> {name(document['to'])}"),
            ("effective from", document["effective_from"]),
            ("preview_id", document["preview_id"]),
            *_profile_text(document["execution_profile"]),
        ]
    )
    gates = render.table(
        [
            {"gate": g["gate"], "ok": "ok" if g["ok"] else "FAILS", "detail": g["detail"]}
            for g in document["gates"]
        ],
        [("gate", "Gate", "l"), ("ok", "", "l"), ("detail", "Evidence", "l")],
    )
    orders = render.table(
        document["trades"],
        [
            ("symbol", "Symbol", "l"),
            ("side", "Side", "l"),
            ("qty", "Qty", "r"),
            ("value", "Value", "r"),
            ("est_cost", "Est. cost", "r"),
        ],
    )
    if document["confirmed"]:
        paper = document["to"] is not None and document["to"]["run_mode"] == "paper"
        done = (
            f"Recorded by {document['confirmed']['by']} at {document['confirmed']['at']}. "
            f"The account decides with its new version from {document['effective_from']}; "
            f"no order was sent{', and none is sent while it runs on paper' if paper else ''}."
        )
    elif document["ok"]:
        done = (
            "Nothing changed. Every gate passed. "
            f"To record it: {again} --confirm {document['preview_id']}"
        )
    elif all(g["ok"] for g in document["gates"]):
        done = "Nothing changed. The execution profile cannot be used, so it cannot be confirmed."
    else:
        done = "Nothing changed. A gate fails, so it cannot be confirmed."
    return render.join(
        head,
        "Gates\n" + gates,
        "Orders at the next decision bar\n" + orders,
        render.record([("est cost", f"{document['est_cost']} {document['currency']}".strip())]),
        done,
    )


def _paper_sessions(env: Env) -> list[dict[str, Any]]:
    """The session of the home's paper state, when it runs a version."""
    from vector_trading.services import paper

    return paper.version_sessions(paper.default_db(env.settings))


def add(app: typer.Typer) -> None:
    @cmd(strategies_app, "fit", "vt.strategies.fit.v1", group="strategies", stream=True)
    def strategies_fit(
        env: Env,
        file: Annotated[
            str | None, typer.Option("--file", help="YAML with the key strategy_fit.")
        ] = None,
        request_json: Annotated[
            str | None, typer.Option("--request-json", help="The request as JSON, @file or -.")
        ] = None,
        until: Annotated[
            str | None, typer.Option("--until", help="Stop after: correlation.")
        ] = None,
        from_version: Annotated[
            str | None, typer.Option("--from-version", help="Refit this NAME@V.")
        ] = None,
        end: Annotated[
            str | None, typer.Option("--end", help="The refit's last day, YYYY-MM-DD.")
        ] = None,
    ) -> Result:
        """Fit a strategy on past data and judge it on later data, or refit a version."""
        from vector_trading.services.strategies import fit, reproduce
        from vector_trading.services.strategies.errors import invalid
        from vector_trading.services.strategies.request import normalise

        if until not in (None, "correlation"):
            raise invalid([("--until", "takes 'correlation' only.")])
        if from_version is not None:
            if file is not None or request_json is not None or until is not None:
                raise invalid([("--from-version", "takes only --end.")])
            if end is None:
                raise invalid([("--end", "a refit needs its last day.")])
            document = reproduce.refit(
                env.settings, env.store, from_version, end, env.cancel, _progress(env)
            )
        else:
            if end is not None:
                raise invalid([("--end", "goes with --from-version.")])
            request = normalise(_request(env, file, request_json))
            document = fit.run_fit(
                env.settings,
                env.store,
                fit.Job(request, until=until),
                env.cancel,
                _progress(env),
            )
        return Result("vt.strategies.fit.v1", document, fit_text(document))

    @cmd(strategies_app, "holdout", "vt.strategies.holdout.v1", group="strategies", stream=True)
    def strategies_holdout(env: Env, run_id: _RUN) -> Result:
        """Look at the holdout of a fit. The look is recorded."""
        from vector_trading.services.strategies.holdout import run_holdout

        document = run_holdout(
            env.settings, env.store, run_id, actor(env), env.cancel, _progress(env)
        )
        return Result("vt.strategies.holdout.v1", document, _holdout_text(document))

    @cmd(strategies_app, "save", "vt.strategies.version.v1", group="strategies")
    def strategies_save(
        env: Env,
        run_id: _RUN,
        name: Annotated[str, typer.Option("--name", help="The strategy's name.")],
        note: Annotated[str, typer.Option("--note", help="What changed.")] = "",
    ) -> Result:
        """Save a fit as the next version of a strategy."""
        from vector_trading.services.strategies import versions

        document = versions.save(env.settings, env.store, run_id, name, note, actor(env))
        return Result("vt.strategies.version.v1", document, _version_text(document))

    @cmd(strategies_app, "list", "vt.strategies.list.v1", group="strategies")
    def strategies_list(env: Env, since: c.Since = None, until: c.Until = None) -> Result:
        """Every strategy with its newest version and its latest fit inside the period."""
        from vector_trading.services.strategies import versions

        low = c.created_bound(since, "--since") if since is not None else None
        high = c.created_bound(until, "--until", end=True) if until is not None else None
        document = versions.listing(env.settings, _paper_sessions(env), low, high)
        rows = [
            {
                "name": item["name"],
                "versions": item["versions"],
                "newest": item["newest"]["version"],
                "dataset": item["newest"]["dataset"],
                "members": item["newest"]["members"],
                "method": item["newest"]["method"],
                "line": metrics_line.text(item["fit_in_window"]["metrics"])
                if item["fit_in_window"]
                else "No fit in this period",
            }
            for item in document["items"]
        ]
        text = render.table(
            rows,
            [
                ("name", "Strategy", "l"),
                ("versions", "Versions", "r"),
                ("newest", "Newest", "r"),
                ("dataset", "Dataset", "l"),
                ("members", "Members", "r"),
                ("method", "Method", "l"),
                ("line", "Out of sample", "l"),
            ],
        )
        return Result("vt.strategies.list.v1", document, text)

    @cmd(
        strategies_app, "method-templates", "vt.strategies.method_templates.v1", group="strategies"
    )
    def strategies_method_templates(env: Env) -> Result:
        """Methods written as code to start from: text only, never run."""
        from vector_trading.services.strategies import method_templates

        document = {"items": method_templates.TEMPLATES}
        text = render.table(
            document["items"],
            [("id", "Template", "l"), ("group", "Group", "l"), ("summary", "", "l")],
        )
        return Result(
            "vt.strategies.method_templates.v1",
            document,
            render.join(text, "Not run: text to start from."),
        )

    @cmd(strategies_app, "show", "vt.strategies.show.v1", group="strategies")
    def strategies_show(
        env: Env,
        name: str,
        version: Annotated[
            int | None, typer.Option("--version", min=1, help="Default: the newest.")
        ] = None,
    ) -> Result:
        """One version of a strategy, where it runs and the list of its versions."""
        from vector_trading.services.strategies import versions

        document = versions.show(env.settings, name, version, _paper_sessions(env))
        text = render.join(
            _version_text(document["version"]),
            "Versions\n"
            + render.table(
                document["versions"],
                [
                    ("version", "Version", "r"),
                    ("created", "Created", "l"),
                    ("members", "Members", "r"),
                    ("method", "Method", "l"),
                    ("sharpe_ratio", "Sharpe", "r"),
                    ("refit_of", "Refit of", "r"),
                ],
            ),
        )
        return Result("vt.strategies.show.v1", document, text)

    @cmd(strategies_app, "diff", "vt.strategies.diff.v1", group="strategies")
    def strategies_diff(
        env: Env,
        a: Annotated[str, typer.Argument(help="NAME@V.")],
        b: Annotated[str, typer.Argument(help="NAME@V.")],
    ) -> Result:
        """What differs between two versions."""
        from vector_trading.services.strategies import versions

        document = versions.diff(env.settings, a, b)
        members = [
            {
                "alpha": m["alpha"],
                "a": _percent(m["a"]["weight"]) if m["a"] else "-",
                "b": _percent(m["b"]["weight"]) if m["b"] else "-",
            }
            for m in document["members"]
        ]
        text = render.join(
            render.table(members, [("alpha", "Member", "l"), ("a", a, "r"), ("b", b, "r")]),
            render.table(
                document["changes"], [("key", "Changed", "l"), ("a", a, "l"), ("b", b, "l")]
            ),
        )
        return Result("vt.strategies.diff.v1", document, text)

    @cmd(strategies_app, "reproduce", "vt.strategies.fit.v1", group="strategies", stream=True)
    def strategies_reproduce(
        env: Env, ref: Annotated[str, typer.Argument(help="NAME@V.")]
    ) -> Result:
        """Run a version's fit again from what it pinned and compare."""
        from vector_trading.services.strategies.reproduce import reproduce

        document = reproduce(env.settings, env.store, ref, env.cancel, _progress(env))
        return Result("vt.strategies.fit.v1", document, fit_text(document))

    @cmd(strategies_app, "history", "vt.strategies.history.v1", group="strategies")
    def strategies_history(
        env: Env,
        account: Annotated[str, typer.Argument(help="CONNECTOR:ACCOUNT.")],
        limit: Annotated[int, typer.Option("--limit", min=1, help="Newest changes.")] = 50,
    ) -> Result:
        """The strategy changes of an account, newest first."""
        from vector_trading.services.strategies import versions

        document = versions.history(env.settings, account, limit)
        shown = [
            {
                **row,
                "symbols": ", ".join(row["symbols"] or ()),
                "execution_profile": _followed(row["execution_profile"]),
            }
            for row in document["items"]
        ]
        text = render.table(
            shown,
            [
                ("at", "At", "l"),
                ("action", "Action", "l"),
                ("strategy", "Strategy", "l"),
                ("version", "Version", "r"),
                ("run_mode", "Mode", "l"),
                ("symbols", "Symbols", "l"),
                ("execution_profile", "Execution profile", "l"),
                ("effective_from", "From", "l"),
                ("by", "By", "l"),
            ],
        )
        return Result("vt.strategies.history.v1", document, text)

    def _change(env: Env, account: str, target: Any, confirm: str | None) -> dict[str, Any]:
        from vector_trading.cli.commands.connectors import _run
        from vector_trading.services.strategies import assign

        return _run(
            env,
            lambda service: (
                assign.preview(env.settings, service, account, target)
                if confirm is None
                else assign.confirm(env.settings, service, account, target, confirm, actor(env))
            ),
        )

    @cmd(strategies_app, "assign", "vt.strategies.assign.v1", group="strategies")
    def strategies_assign(
        env: Env,
        account: Annotated[str, typer.Argument(help="CONNECTOR:ACCOUNT.")],
        version: Annotated[str | None, typer.Argument(help="NAME@V.")] = None,
        rollback: Annotated[
            bool, typer.Option("--rollback", help="Assign the version before the current one.")
        ] = False,
        mode: Annotated[
            str | None,
            typer.Option(
                "--mode",
                help="paper: decide on every bar and send no order. live: send orders, on a demo "
                "account only. Without it the version sends its orders.",
            ),
        ] = None,
        symbol: Annotated[
            list[str] | None,
            typer.Option(
                "--symbol",
                help="Trade only this symbol (repeatable), for a version that leaves it open.",
            ),
        ] = None,
        execution_profile: Annotated[
            str | None,
            typer.Option(
                "--execution-profile",
                help="Work the orders of this version by an execution profile, <id>[@<version>] "
                "or none. Without it the one of the account counts.",
            ),
        ] = None,
        confirm: Annotated[
            str | None,
            typer.Option("--confirm", help="Record the change a preview showed (its preview_id)."),
        ] = None,
    ) -> Result:
        """Preview giving an account a strategy version; with --confirm, record the change.

        --mode, --symbol and --execution-profile are part of the preview: give --confirm the
        same ones."""
        from vector_trading.services.strategies.assign import ASSIGN, ROLLBACK, Target
        from vector_trading.services.strategies.errors import invalid

        if (version is None) == (not rollback):
            raise invalid([("version", "give one of NAME@V or --rollback.")])
        action, symbols = ROLLBACK if rollback else ASSIGN, tuple(symbol) if symbol else None
        target = Target(action, version, mode, symbols, execution_profile)
        document = _change(env, account, target, confirm)
        words = [account, "--rollback" if rollback else str(version)]
        words += ["--mode", mode] if mode else []
        words += [word for name in symbols or () for word in ("--symbol", name)]
        words += ["--execution-profile", execution_profile] if execution_profile else []
        again = f"vth strategies assign {shlex.join(words)}"
        return Result("vt.strategies.assign.v1", document, _assign_text(document, again))

    @cmd(strategies_app, "unassign", "vt.strategies.assign.v1", group="strategies")
    def strategies_unassign(
        env: Env,
        account: Annotated[str, typer.Argument(help="CONNECTOR:ACCOUNT.")],
        confirm: Annotated[
            str | None,
            typer.Option("--confirm", help="Record the change a preview showed (its preview_id)."),
        ] = None,
    ) -> Result:
        """Preview taking an account's version away; with --confirm, record it. The positions
        stay as they are."""
        from vector_trading.services.strategies.assign import UNASSIGN, Target

        document = _change(env, account, Target(UNASSIGN), confirm)
        return Result(
            "vt.strategies.assign.v1",
            document,
            _assign_text(document, f"vth strategies unassign {account}"),
        )

    from vector_trading.cli.commands import strategies_research

    strategies_research.add(strategies_app)
    app.add_typer(strategies_app, name="strategies")
