"""``profiles``, ``ta`` and ``series-api`` (Spec 28 section 4.2)."""

from typing import Annotated

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.runner import Env, Result, cmd

profiles_app = typer.Typer(help="Market profiles.", no_args_is_help=True)
ta_app = typer.Typer(help="Technical analysis operators.", no_args_is_help=True)
metrics_app = typer.Typer(help="Backtest metrics.", no_args_is_help=True)


def add(app: typer.Typer) -> None:
    app.add_typer(profiles_app, name="profiles")
    app.add_typer(ta_app, name="ta")
    app.add_typer(metrics_app, name="metrics")

    @cmd(profiles_app, "list", "vt.profiles.list.v1", group="profiles")
    def profiles_list(env: Env) -> Result:
        """List the built-in and user profiles."""
        from vector_trading.services import profiles

        rows = profiles.list_profiles(env.settings)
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
    def profiles_show(env: Env, profile_id: str) -> Result:
        """Show every field of a profile."""
        from vector_trading.services import profiles

        data = profiles.get_profile(env.settings, profile_id).to_dict()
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
        data = profiles.validate_yaml(text_in)
        text = (
            "Valid."
            if data["valid"]
            else "Invalid:\n" + "\n".join(f"  - {p}" for p in data["problems"])
        )
        result = Result("vt.profiles.validate.v1", data, text)
        result.exit_code = 0 if data["valid"] else 1
        return result

    @cmd(profiles_app, "calendar", "vt.profiles.calendar.v1", group="profiles")
    def profiles_calendar(
        env: Env,
        profile_id: str,
        start: Annotated[str, typer.Option("--from", help="First day, YYYY-MM-DD.")],
        end: Annotated[str, typer.Option("--to", help="Last day, YYYY-MM-DD.")],
    ) -> Result:
        """The trading days of a profile between two dates (weekmask and holidays)."""
        from datetime import date, timedelta

        from vector_trading.errors import ConfigError
        from vector_trading.services import profiles

        try:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError as exc:
            raise ConfigError(f"dates must look like 2026-03-01: {exc}") from exc
        if last < first or (last - first).days > 3660:
            raise ConfigError("--to must not be before --from, and the range at most 10 years.")
        profile = profiles.get_profile(env.settings, profile_id)
        mask, holidays = profile.weekmask, set(profile.holidays)
        days = [
            first + timedelta(days=i)
            for i in range((last - first).days + 1)
            if mask[(first + timedelta(days=i)).weekday()] == "1"
            and (first + timedelta(days=i)).isoformat() not in holidays
        ]
        data = {
            "profile": profile_id,
            "timezone": profile.timezone,
            "sessions": list(profile.trading_sessions),
            "from": start,
            "to": end,
            "days": [d.isoformat() for d in days],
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
