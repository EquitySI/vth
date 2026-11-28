"""``profiles``, ``ta`` and ``series-api`` (Spec 28 section 4.2)."""

import os
from pathlib import Path
from typing import Annotated

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd

profiles_app = typer.Typer(help="Market profiles.", no_args_is_help=True)
ta_app = typer.Typer(help="Technical analysis operators.", no_args_is_help=True)
metrics_app = typer.Typer(help="Backtest metrics.", no_args_is_help=True)


def _reference(env: Env, profile_id: str) -> str:
    """``profile_id``, checked: a gateway call or a bot names files in the profiles directory only.

    A phone or a bot cannot read files on this machine, so a path that leaves the profiles
    directory would widen what they can read (Spec 30 section 4, Spec 31 section 5).
    """
    from vector_trading.errors import ConfigError
    from vector_trading.services import profiles

    local = not env.call.capture and not os.environ.get("VT_BOT_ID")
    if local or not profiles.is_path(profile_id):
        return profile_id
    directory = env.settings.profiles_dir.resolve()
    path = Path(profile_id).expanduser().resolve()
    if not path.is_relative_to(directory):
        raise ConfigError(f"here a profile file must be inside {directory}; give its id instead.")
    return str(path)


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
        from vector_trading.services import profiles

        rows = profiles.list_profiles(env.settings)
        for r in rows:
            if r["overrides"]:
                env.notice(profiles.override_notice(r["id"]))
        shown = [
            {
                "id": r["id"],
                "source": "built-in" if r["builtin"] else "user",
                "currency": (r["profile"] or {}).get("currency"),
                "valid": r["valid"],
                "description": ((r["profile"] or {}).get("description") or "")[:60],
            }
            for r in rows
        ]
        text = render.table(
            shown,
            [
                ("id", "Profile", "l"),
                ("source", "Source", "l"),
                ("currency", "Currency", "l"),
                ("valid", "Valid", "l"),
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

        reference = _reference(env, profile_id)
        _notice_override(env, reference)
        data = profiles.get_profile(env.settings, reference).to_dict()
        return Result(
            "vt.profiles.show.v1",
            data,
            render.record([(k, v) for k, v in data.items()]),
        )

    @cmd(profiles_app, "validate", "vt.profiles.validate.v1", group="profiles")
    def profiles_validate(
        env: Env, file: Annotated[str, typer.Argument(help="YAML file, or - for stdin.")]
    ) -> Result:
        """Validate a profile file and list every problem."""
        from vector_trading.services import profiles

        text_in = c.text_arg(env, "-" if file == "-" else f"@{file}")
        data = profiles.validate_yaml(text_in, env.settings)
        text = (
            "Valid."
            if data["valid"]
            else "Invalid:\n" + "\n".join(f"  - {p}" for p in data["problems"])
        )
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
        reference = _reference(env, profile_id)
        _notice_override(env, reference)
        profile = profiles.get_profile(env.settings, reference)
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
