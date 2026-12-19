"""``profiles``, ``ta`` and ``series-api`` (Spec 28 section 4.2)."""

import os
import sys
from pathlib import Path
from typing import Annotated

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd

profiles_app = typer.Typer(help="Market profiles.", no_args_is_help=True)
ta_app = typer.Typer(help="Technical analysis operators.", no_args_is_help=True)
metrics_app = typer.Typer(help="Backtest metrics.", no_args_is_help=True)


def _local(env: Env, typed: str) -> bool:
    """True when ``typed`` comes from a person on the local command line, as for ``--profile``.

    The same local call as ``runner.local_profile``: no gateway call, no ``VT_BOT_ID``, the value
    is in this process's own argv, and this process leads the foreground process group of its
    terminal. Only that call may name a profile file outside the profiles directory (Spec 30
    section 4, Spec 31 section 5); every other caller fails closed.
    """
    if env.call.capture or runner._CALL.get() is not None or os.environ.get("VT_BOT_ID"):
        return False
    if typed not in sys.argv[1:]:
        return False
    return runner._leads_terminal()


def _typed_word(option: str, short: str, value: Path) -> str:
    """The word of this process's argv that gave the path ``value`` (``-o FILE``, ``--output=FILE``
    or ``-oFILE``; Typer keeps ``./x`` as ``x``), else ``str(value)``."""
    for word in sys.argv[1:]:
        for form in (word, word.removeprefix(f"{option}="), word.removeprefix(short)):
            if form and Path(form) == value:
                return word
    return str(value)


def _notice_override(env: Env, profile_id: str) -> None:
    """Print the one-line notice when a user profile replaces the built-in ``profile_id``."""
    from vector_trading.services import profiles

    if profiles.is_path(profile_id):
        return
    source = profiles.profile_files(env.settings).get(profile_id)
    if source is not None and source.overrides:
        env.notice(profiles.override_notice(profile_id))


def add(app: typer.Typer) -> None:
    app.add_typer(profiles_app, name="profiles")
    app.add_typer(ta_app, name="ta")
    app.add_typer(metrics_app, name="metrics")

    @cmd(profiles_app, "list", "vt.profiles.list.v1", group="profiles")
    def profiles_list(env: Env) -> Result:
        """List the built-in and user profiles."""
        from vector_trading.services import plugin_profiles, profiles

        rows = profiles.list_profiles(env.settings)
        for r in rows:
            if r["overrides"]:
                env.notice(profiles.override_notice(r["id"]))
        shown = [
            {
                "id": r["id"],
                "source": "built-in"
                if r["builtin"]
                else plugin_profiles.origin_of(env.settings.profiles_dir / r["file"]) or "user",
                "kind": r["kind"],
                "currency": (r["profile"] or {}).get("currency"),
                "valid": r["valid"],
                "profile_hash": r["profile_hash"],
                "description": ((r["profile"] or {}).get("description") or "")[:60],
            }
            for r in rows
        ]
        text = render.table(
            shown,
            [
                ("id", "Profile", "l"),
                ("source", "Source", "l"),
                ("kind", "Kind", "l"),
                ("currency", "Currency", "l"),
                ("valid", "Valid", "l"),
                ("profile_hash", "Hash", "l"),
                ("description", "Description", "l"),
            ],
        )
        return Result("vt.profiles.list.v1", {"items": rows}, text)

    @cmd(profiles_app, "show", "vt.profiles.show.v1", group="profiles")
    def profiles_show(
        env: Env,
        profile_id: Annotated[str, typer.Argument(help="A profile id or a YAML file path.")],
    ) -> Result:
        """Show every field of a profile (an id or a file path)."""
        from vector_trading.services import profiles

        _notice_override(env, profile_id)
        profile = profiles.get_profile(
            env.settings, profile_id, any_path=_local(env, profile_id), kinds=profiles.KINDS
        )
        data = {**profile.to_dict(), "kind": profile.kind, "profile_hash": profile.profile_hash}
        return Result(
            "vt.profiles.show.v1",
            data,
            render.record([(k, v) for k, v in data.items()]),
        )

    @cmd(profiles_app, "validate", "vt.profiles.validate.v1", group="profiles")
    def profiles_validate(
        env: Env,
        file: Annotated[str, typer.Argument(help="A profile id, a YAML file, or - for stdin.")],
    ) -> Result:
        """Validate a profile file and list every problem."""
        from vector_trading.services import profiles

        local = file != "-" and _local(env, file)
        if file != "-" and not profiles.is_path(file) and not (local and Path(file).is_file()):
            file = str(profiles.find_profile(env.settings, file).path)  # a profile id
        elif file != "-" and not local:
            file = str(profiles.profile_path(env.settings, file))
        text_in = c.text_arg(env, "-" if file == "-" else f"@{file}")
        data = profiles.validate_yaml(text_in, env.settings)
        if data["valid"]:
            pairs = [(key, data[key]) for key in ("kind", "profile_hash")]
            text = "Valid.\n" + render.record(pairs)
        else:
            text = "Invalid:\n" + "\n".join(f"  - {p}" for p in data["problems"])
        result = Result("vt.profiles.validate.v1", data, text)
        result.exit_code = 0 if data["valid"] else 1
        return result

    @cmd(profiles_app, "init", "vt.profiles.init.v1", group="profiles", gateway=False)
    def profiles_init(
        env: Env,
        output: Annotated[Path, typer.Option("--output", "-o", help="The new YAML file.")],
        extends: Annotated[
            str | None, typer.Option("--extends", help="Copy this profile id, then override.")
        ] = None,
    ) -> Result:
        """Write a new profile file; its market_id is the file name (never overwrites)."""
        from vector_trading.services import profiles

        # --output works only on a person's own terminal (common.local_file).
        fix = "Run it on your terminal: vth profiles init -o FILE"
        c.local_file(_typed_word("--output", "-o", output), "--output", "FILE", fix)
        data = profiles.init_profile(env.settings, output, extends)
        return Result("vt.profiles.init.v1", data, f"Wrote {data['file']}.")

    @cmd(profiles_app, "calendar", "vt.profiles.calendar.v1", group="profiles")
    def profiles_calendar(
        env: Env,
        profile_id: str,
        start: Annotated[str, typer.Option("--from", help="First day, YYYY-MM-DD.")],
        end: Annotated[str, typer.Option("--to", help="Last day, YYYY-MM-DD.")],
    ) -> Result:
        """The trading days of a profile between two dates (weekmask and holidays)."""
        from datetime import date

        from vector_trading import _core
        from vector_trading.errors import ConfigError
        from vector_trading.services import profiles

        try:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError as exc:
            raise ConfigError(f"dates must look like 2026-03-01: {exc}") from exc
        if last < first or (last - first).days > 3660:
            raise ConfigError("--to must not be before --from, and the range at most 10 years.")
        _notice_override(env, profile_id)
        profile = profiles.get_profile(env.settings, profile_id, any_path=_local(env, profile_id))
        days = _core.TradingCalendar(profile).trading_days(first.isoformat(), last.isoformat())
        data = {
            "profile": profile_id,
            "timezone": profile.timezone,
            "sessions": list(profile.trading_sessions),
            "from": start,
            "to": end,
            "days": days,
            "count": len(days),
        }
        text = render.join(
            render.record(
                [
                    ("profile", profile_id),
                    ("timezone", profile.timezone),
                    ("sessions", ", ".join(profile.trading_sessions)),
                    ("trading days", len(days)),
                ]
            ),
            ", ".join(data["days"]),
        )
        return Result("vt.profiles.calendar.v1", data, text)

    @cmd(metrics_app, "list", "vt.metrics.list.v1", group="metrics")
    def metrics_list(env: Env) -> Result:
        """The metrics every backtest reports, with what they mean."""
        from vector_trading import _core

        rows = [{"key": k, "description": d} for k, d in _core.metrics_catalog()]
        text = render.table(rows, [("key", "Metric", "l"), ("description", "Meaning", "l")])
        return Result("vt.metrics.list.v1", {"items": rows}, text)

    @cmd(ta_app, "list", "vt.ta.list.v1", group="ta")
    def ta_list(
        env: Env,
        query: Annotated[str | None, typer.Option("--query", "-q", help="Filter by name.")] = None,
    ) -> Result:
        """List the technical analysis operators."""
        from vector_trading.services import catalog

        rows = catalog.operators()
        if query:
            rows = [r for r in rows if query.lower() in str(r.get("name", "")).lower()]
        keys = ["name", "kind", "tier", "memory"]
        text = render.table(rows, [(k, k.capitalize(), "l") for k in keys if rows and k in rows[0]])
        return Result("vt.ta.list.v1", {"items": rows}, text)

    @cmd(app, "series-api", "vt.series_api.v1")
    def series_api(env: Env) -> Result:
        """The alpha-facing methods of Series, DataFrame and the blocked ones."""
        from vector_trading.services import catalog

        data = catalog.series_api()
        lines = []
        for cls in ("Series", "Rolling", "Ewm", "DataFrame"):
            lines.append(f"{cls}: " + ", ".join(m["name"] for m in data[cls]))
        lines.append("Blocked: " + ", ".join(b["name"] for b in data["blocked"]))
        return Result("vt.series_api.v1", data, "\n".join(lines))
