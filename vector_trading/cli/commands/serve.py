"""``serve``, ``ui`` and ``tui``: start a client (Spec 28 section 4.2, group clients)."""

import shutil
import subprocess
import threading
import webbrowser
from typing import Annotated

import typer

from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError


def _local(host: str, allow_remote: bool) -> None:
    if host not in ("127.0.0.1", "localhost", "::1") and not allow_remote:
        raise ConfigError(
            f"'{host}' is not a local address. The server runs your alpha code without a login; "
            "pass --allow-remote only on a network you trust."
        )


def _run_server(env: Env, host: str, port: int, reload: bool) -> None:
    import os

    import uvicorn

    if env.settings.home:
        os.environ["VT_HOME"] = str(env.settings.home)
    uvicorn.run(
        "vector_trading.server.app:create_app", host=host, port=port, factory=True, reload=reload
    )


def add(app: typer.Typer) -> None:
    @cmd(app, "serve", "vt.serve.v1", gateway=False)
    def serve(
        env: Env,
        host: Annotated[str, typer.Option(help="Address to bind.")] = "127.0.0.1",
        port: Annotated[int, typer.Option(help="Port.")] = 8000,
        allow_remote: Annotated[bool, typer.Option(help="Allow a non-local address.")] = False,
        reload: Annotated[bool, typer.Option(help="Reload on code changes (development).")] = False,
    ) -> Result:
        """Start the gateway and the web UI (one process)."""
        _local(host, allow_remote)
        typer.echo(
            f"VectorTrading on http://{host}:{port}  (gateway: /api/v1/cli, docs: /docs)", err=True
        )
        _run_server(env, host, port, reload)
        return Result("vt.serve.v1", {"host": host, "port": port}, "")

    @cmd(app, "ui", "vt.ui.v1", gateway=False)
    def ui(
        env: Env,
        port: Annotated[int, typer.Option(help="Port.")] = 8000,
        no_open: Annotated[
            bool, typer.Option("--no-open", help="Do not open the browser.")
        ] = False,
    ) -> Result:
        """Start the gateway and open the web UI in the browser."""
        url = f"http://127.0.0.1:{port}"
        if not no_open:
            threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        typer.echo(f"VectorTrading on {url}", err=True)
        _run_server(env, "127.0.0.1", port, False)
        return Result("vt.ui.v1", {"url": url}, "")

    @cmd(app, "tui", "vt.tui.v1", gateway=False)
    def tui(
        env: Env,
        binary: Annotated[str | None, typer.Option(help="Path of the pbt-tui executable.")] = None,
    ) -> Result:
        """Start the terminal UI (the separate pbt-tui program)."""
        found = binary or shutil.which("pbt-tui")
        if not found:
            raise ConfigError(
                "the terminal UI is not installed. Build it with: "
                "cargo install --path apps/tui, or pass --binary PATH."
            )
        code = subprocess.call([found, "--home", str(env.settings.home)])  # noqa: S603
        return Result("vt.tui.v1", {"exit_code": code}, "")
