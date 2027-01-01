"""``version``, ``doctor``, ``config`` and ``update`` (Spec 28 section 4.2, group core)."""

import platform
import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.version import __version__

config_app = typer.Typer(help="Show how the application is configured.", no_args_is_help=True)
#: The last line of an update: it installs no plugin, and a new vth may need one that the old had.
AFTER_RESTART = "After the restart, vth doctor names the plugins that this home misses."

update_app = typer.Typer(help="Check for and install a newer release.", no_args_is_help=True)

_FORCE_CHECK = Annotated[bool, typer.Option("--force", help="Ignore the 15-minute cache.")]
_FORCE_INSTALL = Annotated[
    bool,
    typer.Option(
        "--force",
        help=(
            "Ask GitHub again; when the newest release is this version, reinstall it with its "
            "pinned dependencies. Never installs an older version."
        ),
    ),
]
_PRERELEASE = Annotated[bool, typer.Option("--prerelease", help="Include pre-releases.")]


def register(app: typer.Typer) -> None:
    app.add_typer(config_app, name="config")
    app.add_typer(update_app, name="update")


def add(app: typer.Typer) -> None:
    """Attach the core commands to the root app."""
    register(app)

    @cmd(app, "version", "vt.version.v1")
    def version(env: Env) -> Result:
        """Print the package, engine and Python versions."""
        from vector_trading import _core

        data = {
            "version": __version__,
            "engine": _core.version(),
            "python": platform.python_version(),
        }
        text = (
            f"vector-trading {data['version']} (engine {data['engine']}, python {data['python']})"
        )
        return Result("vt.version.v1", data, text)

    @cmd(app, "doctor", "vt.doctor.v1")
    def doctor(env: Env) -> Result:
        """Check that the engine loads and the data directories are usable."""
        checks: list[dict[str, str]] = []

        def add_check(name: str, status: str, detail: str) -> None:
            checks.append({"check": name, "status": status, "detail": detail})

        add_check("python", "ok", f"{platform.python_version()} at {sys.executable}")
        try:
            from vector_trading import _core

            add_check("engine", "ok", f"vector_trading._core {_core.version()}")
        except Exception as exc:
            add_check("engine", "fail", f"cannot import the engine: {exc}. Run maturin develop.")
        settings = env.settings
        for label, path in (
            ("home", settings.home),
            ("data", settings.data_dir),
            ("alphas", settings.alphas_dir),
            ("profiles", settings.profiles_dir),
        ):
            writable = Path(path).exists() and _writable(Path(path))
            add_check(label, "ok" if writable else "fail", str(path))
        try:
            env.store.list_runs(None, None, None, None, None, "created", True, 1, 1)
            add_check("store", "ok", str(settings.db_path))
        except Exception as exc:
            add_check("store", "fail", f"{settings.db_path}: {exc}")
        from vector_trading.services import plugin_needs

        # A home without one of its plugins still works for the rest: a warning, not a failure.
        complete, detail = plugin_needs.summary(settings)
        add_check("plugins", "ok" if complete else "warn", detail)
        ok = all(c["status"] != "fail" for c in checks)
        text = render.table(
            checks, [("check", "Check", "l"), ("status", "Status", "l"), ("detail", "Detail", "l")]
        )
        result = Result("vt.doctor.v1", {"ok": ok, "checks": checks}, text)
        result.exit_code = 0 if ok else 1
        return result

    @cmd(config_app, "show", "vt.config.v1", group="config")
    def config_show(env: Env) -> Result:
        """Show the directories and limits in use."""
        s = env.settings
        data = {
            "home": str(s.home),
            "data_dir": str(s.data_dir),
            "alphas_dir": str(s.alphas_dir),
            "profiles_dir": str(s.profiles_dir),
            "db_path": str(s.db_path),
            "max_jobs": s.max_jobs,
            "max_upload_mb": s.max_upload_mb,
            "demo_only": s.demo_only,
        }
        from vector_trading.services import data_settings

        limits = data_settings.load(s.data_dir)
        values = {limit.key: getattr(limits, limit.key) for limit in data_settings.LIMITS}
        rows = list(data.items())
        rows += [(key, f"{value} ({limits.sources[key]})") for key, value in values.items()]
        data = {**data, **values, "from": dict(limits.sources)}
        warnings = [limits.notice] if limits.notice else []
        return Result("vt.config.v1", data, render.record(rows), warnings=warnings)

    @cmd(update_app, "check", "vt.update.check.v1", group="update")
    def update_check(
        env: Env, force: _FORCE_CHECK = False, prerelease: _PRERELEASE = False
    ) -> Result:
        """Check whether a newer release is published."""
        from vector_trading.services import updater

        data = updater.check_update(env.http(), force=force, include_prerelease=prerelease)
        return Result("vt.update.check.v1", data, render.record(_update_rows(data)))

    @cmd(update_app, "install", "vt.update.install.v1", group="update", stream=True)
    def update_install(
        env: Env, force: _FORCE_INSTALL = False, prerelease: _PRERELEASE = False
    ) -> Result:
        """Install the newest release (wheel installations only)."""
        from vector_trading.services import updater

        data = updater.install_update(
            env.http(),
            force=force,
            include_prerelease=prerelease,
            progress=env.progress,
            cancel=env.cancel,
        )
        if data["updated"]:
            data = {**data, "message": f"{data['message']}\n{AFTER_RESTART}"}
        return Result("vt.update.install.v1", data, data["message"])


def _update_rows(data: dict[str, Any]) -> list[tuple[str, Any]]:
    keys = (
        "current_version",
        "latest_version",
        "update_available",
        "install_mode",
        "release_url",
        "published_at",
    )
    return [(key, data[key]) for key in keys]


def _writable(path: Path) -> bool:
    probe = path / ".vt-write-test"
    try:
        probe.write_text("x")
        probe.unlink()
    except OSError:
        return False
    return True
