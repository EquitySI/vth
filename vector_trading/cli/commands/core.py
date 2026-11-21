"""``version``, ``doctor`` and ``config`` (Spec 28 section 4.2, group core)."""

import platform
import sys
from pathlib import Path

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.version import __version__

config_app = typer.Typer(help="Show how the application is configured.", no_args_is_help=True)


def register(app: typer.Typer) -> None:
    app.add_typer(config_app, name="config")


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
        ok = all(c["status"] == "ok" for c in checks)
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
        }
        return Result("vt.config.v1", data, render.record(list(data.items())))


def _writable(path: Path) -> bool:
    probe = path / ".vt-write-test"
    try:
        probe.write_text("x")
        probe.unlink()
    except OSError:
        return False
    return True
