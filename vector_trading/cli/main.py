"""``pbt``: serve the UI and API, list alphas, create data, run a backtest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from vector_trading import _core
from vector_trading.version import __version__

app = typer.Typer(name="pbt", help="VectorTrading command line.", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the package and engine versions."""
    typer.echo(f"vector-trading {__version__} (engine {_core.version()})")


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Address to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
    allow_remote: Annotated[bool, typer.Option(help="Allow a non-local address.")] = False,
    reload: Annotated[bool, typer.Option(help="Reload on code changes (development).")] = False,
) -> None:
    """Start the API server and the UI (one process)."""
    import uvicorn

    if host not in ("127.0.0.1", "localhost", "::1") and not allow_remote:
        raise typer.BadParameter(
            f"'{host}' is not a local address. The server runs your alpha code without a login; "
            "pass --allow-remote only on a network you trust.",
            param_hint="--host",
        )
    typer.echo(f"VectorTrading on http://{host}:{port}  (API docs: /docs)")
    uvicorn.run(
        "vector_trading.server.app:create_app", host=host, port=port, factory=True, reload=reload
    )


@app.command()
def alphas() -> None:
    """List the alphas in the alphas directory."""
    from vector_trading.services import alphas as alpha_service
    from vector_trading.services.settings import load_settings

    for row in alpha_service.list_all(load_settings().ensure()):
        params = ", ".join(f"{p['name']}={p['default']!r}" for p in row["params"])
        status = f"ERROR {row['error']}" if row.get("error") else params
        typer.echo(f"{row['name']:<28} {status}")


@app.command()
def sample(
    dataset_id: str = "sample_panel",
    symbols: int = 5,
    bars: int = 1500,
    interval: str = "60m",
    seed: int = 7,
) -> None:
    """Write the reproducible sample panel into the data directory."""
    from vector_trading.services import data
    from vector_trading.services.settings import load_settings

    info = data.generate_sample(load_settings().ensure(), dataset_id, symbols, bars, interval, seed)
    typer.echo(json.dumps(info, indent=2))


@app.command()
def backtest(
    alpha: str,
    dataset: str = "sample_panel",
    profile: str = "binance_spot",
    param: Annotated[list[str] | None, typer.Option("--param", "-p", help="name=value")] = None,
    output: Annotated[Path | None, typer.Option(help="Write the metrics as JSON.")] = None,
) -> None:
    """Run a backtest and print its metrics."""
    from vector_trading.services import backtest as backtest_service
    from vector_trading.services.settings import load_settings
    from vector_trading.services.store import Store

    params: dict[str, object] = {}
    for item in param or []:
        key, _, raw = item.partition("=")
        try:
            params[key] = json.loads(raw)
        except json.JSONDecodeError:
            params[key] = raw
    settings = load_settings().ensure()
    result = backtest_service.run_backtest(
        settings,
        Store(settings.db_path),
        {"alpha": alpha, "dataset": dataset, "profile": profile, "params": params},
        progress=lambda stage, percent, label: typer.echo(
            f"[{percent:5.1f}%] {stage} {label}", err=True
        ),
    )
    text = json.dumps(result["metrics"], indent=2)
    if output:
        output.write_text(text)
    typer.echo(text)
    typer.echo(f"run {result['run_id']} stored", err=True)


if __name__ == "__main__":
    app()
