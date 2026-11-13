"""VectorTrading Unified Standalone Python CLI (pbt).

Interacts directly in-process with core engine, runners, and SQLite database.
Zero background server requirement for backtesting, optimizing, querying, filtering, and paging.
"""

import os
import sys
import math
import importlib.util
from pathlib import Path
from typing import Optional, List
import yaml
import typer
from rich.console import Console
from rich.table import Table

import polars as pl
from vector_trading.core.dataframe import DataFrame
from vector_trading.core.registry import ALPHAS, get_alpha, list_alphas
from vector_trading.core.profile import (
    get_profile,
    list_profiles,
    load_profile_file,
    ProfileValidationError,
    PROFILES,
)
from vector_trading.engine.backtest import BacktestEngine
from vector_trading.optimize.runner import optimize
from vector_trading.optimize.grid import parse_grid_spec
from vector_trading.optimize.snapshots import SnapshotStore, DEFAULT_DB_PATH

app = typer.Typer(
    name="pbt",
    help="VectorTrading: Standalone Vectorized Quantitative Trading Engine & Snapshot Manager.",
    no_args_is_help=True,
)
console = Console()

runs_app = typer.Typer(help="Query, filter, inspect, and paginate historical simulation snapshots.")
app.add_typer(runs_app, name="runs")

# Backward-compatible alias for runs
history_app = typer.Typer(help="Alias for 'runs' command group.")
app.add_typer(history_app, name="history")

alphas_app = typer.Typer(help="List and inspect registered alpha strategies.")
app.add_typer(alphas_app, name="alphas")

data_app = typer.Typer(help="Parquet market data operations and validation.")
app.add_typer(data_app, name="data")

profiles_app = typer.Typer(
    help="Inspect, validate, and manage market profiles (built-in and custom)."
)
app.add_typer(profiles_app, name="profiles")


def _load_strategy_file(path_str: str):
    """Dynamically import a Python strategy file to trigger @register_alpha."""
    path = Path(path_str)
    if not path.exists():
        raise FileNotFoundError(f"Strategy file not found: {path}")

    strat_dir = str(path.parent.resolve())
    if strat_dir not in sys.path:
        sys.path.insert(0, strat_dir)

    module_name = f"_strat_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load strategy from: {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)


@app.command("backtest")
@app.command("simulate")
def backtest_cmd(
    strategy: str = typer.Option(..., "--strategy", "-s", help="Path to strategy Python file."),
    data: str = typer.Option(
        "data/sample_vn30_panel.parquet", "--data", "-d", help="Path to Parquet data panel."
    ),
    profile: str = typer.Option("vn_stock_hsx", "--profile", "-p", help="Market profile."),
    cash: float = typer.Option(1_000_000_000.0, "--cash", help="Initial cash balance."),
    set_param: Optional[List[str]] = typer.Option(
        None, "--set", help="Override parameter: key=value."
    ),
    database: str = typer.Option(
        DEFAULT_DB_PATH, "--database", help="SQLite database path to store snapshot."
    ),
    save_run: bool = typer.Option(
        True, "--save/--no-save", help="Automatically persist simulation run to SQLite."
    ),
):
    """Execute standalone historical backtest/simulation directly in-process (no server required)."""
    console.print(f"[bold blue]Loading strategy:[/] {strategy}")
    _load_strategy_file(strategy)

    if not ALPHAS:
        console.print("[red]Error: No @register_alpha strategy found in file.[/]")
        raise typer.Exit(1)

    alpha_meta = list(ALPHAS.values())[-1]
    console.print(f"[green]✓ Strategy registered:[/] [bold]{alpha_meta.name}[/]")

    data_path = Path(data)
    if not data_path.exists():
        console.print(f"[red]Error: Data file not found:[/] {data_path}")
        console.print("[yellow]Tip: Run 'bash setup.sh' to generate sample data.[/]")
        raise typer.Exit(1)

    df = DataFrame.read_parquet(data_path)
    prof = get_profile(profile)

    params = dict(alpha_meta.default_params)
    if set_param:
        for item in set_param:
            if "=" in item:
                k, v = item.split("=", 1)
                try:
                    import ast

                    params[k.strip()] = ast.literal_eval(v.strip())
                except Exception:
                    params[k.strip()] = v.strip()

    console.print(f"[cyan]Running simulation with parameters:[/] {params}")
    engine = BacktestEngine(profile=prof, initial_cash=cash)
    res = engine.run(df=df, alpha_fn=alpha_meta.fn, params=params)

    console.print(res.summary())

    if save_run:
        import hashlib, json

        store = SnapshotStore(db_path=database)
        run_config = {"alpha": alpha_meta.name, "profile": prof.market_id, "params": params}
        run_id = hashlib.sha256(json.dumps(run_config, sort_keys=True).encode()).hexdigest()[:16]
        store.save_run(
            run_id=run_id,
            alpha_name=alpha_meta.name,
            profile=prof.market_id,
            objective="sharpe_ratio",
            combinations=1,
            source_sha="single_sim",
            initial_cash=cash,
            config=run_config,
        )
        store.save_step(
            run_id=run_id,
            idx=0,
            params=params,
            metrics=res.metrics,
            seconds=0.0,
            eligible=1,
        )
        store.update_ranks_and_best(run_id=run_id)
        console.print(f"[green]✓ Simulation snapshot recorded in {database} (Run ID: {run_id})[/]")


@app.command("optimize")
def optimize_cmd(
    strategy: str = typer.Option(..., "--strategy", "-s", help="Path to strategy Python file."),
    data: str = typer.Option(
        "data/sample_vn30_panel.parquet", "--data", "-d", help="Path to Parquet data panel."
    ),
    profile: str = typer.Option("vn_stock_hsx", "--profile", "-p", help="Market profile."),
    grid: Optional[List[str]] = typer.Option(
        None, "--grid", "-g", help="Grid spec, e.g. 'fast_span=[8,10,12]'."
    ),
    config: Optional[str] = typer.Option(None, "--config", "-c", help="YAML config file path."),
    constraint: Optional[str] = typer.Option(
        None, "--constraint", help="Constraint expression, e.g. 'fast < slow'."
    ),
    objective: str = typer.Option("sharpe_ratio", "--objective", "-o", help="Ranking objective."),
    top: int = typer.Option(10, "--top", help="Top N snapshots to display."),
    max_combos: Optional[int] = typer.Option(None, "--max-combos", help="Max combinations limit."),
    database: str = typer.Option(DEFAULT_DB_PATH, "--database", help="SQLite snapshots DB path."),
):
    """Execute standalone parameter grid optimization directly in-process (no server required)."""
    _load_strategy_file(strategy)
    if not ALPHAS:
        console.print("[red]Error: No @register_alpha strategy found in file.[/]")
        raise typer.Exit(1)

    alpha_meta = list(ALPHAS.values())[-1]
    df = DataFrame.read_parquet(data)
    prof = get_profile(profile)

    search_grid = {}
    if config:
        with open(config, "r") as f:
            cfg = yaml.safe_load(f)
            if "grid" in cfg:
                search_grid.update(cfg["grid"])
            if not constraint and "constraint" in cfg:
                constraint = cfg["constraint"]

    if grid:
        for g in grid:
            k, vals = parse_grid_spec(g)
            search_grid[k] = vals

    if not search_grid:
        console.print("[yellow]No search grid provided! Using baseline default parameters.[/]")
        for k, v in alpha_meta.default_params.items():
            search_grid[k] = [v]

    console.print(f"[bold cyan]Launching Optimization for {alpha_meta.name}...[/]")
    console.print(f"Grid: {search_grid}")

    res = optimize(
        alpha=alpha_meta.fn,
        df=df,
        grid=search_grid,
        profile=prof,
        objective=objective,
        constraint=constraint,
        max_combos=max_combos,
        db_path=database,
    )

    console.print(res.ranking_table())
    console.print(f"[green]✓ Snapshots saved to SQLite:[/] {database} (Run ID: {res.run_id})")


# =============================================================================
# Runs & History Subcommands (Query, Filter, Paging, Show)
# =============================================================================
def _render_runs_list(
    alpha: Optional[str], profile: Optional[str], page: int, page_size: int, database: str
):
    store = SnapshotStore(db_path=database)
    total_runs = store.count_runs(alpha_name=alpha, profile=profile)

    if total_runs == 0:
        console.print(f"[yellow]No simulation runs found in {database} matching criteria.[/]")
        return

    total_pages = max(1, math.ceil(total_runs / page_size))
    page = max(1, min(page, total_pages))
    offset = (page - 1) * page_size

    runs = store.list_runs(alpha_name=alpha, profile=profile, limit=page_size, offset=offset)

    title = f"Historical Simulation Runs (Page {page}/{total_pages} - Total {total_runs} runs)"
    table = Table(title=title)
    table.add_column("Run ID", style="cyan")
    table.add_column("Date (UTC)", style="magenta")
    table.add_column("Alpha", style="bold green")
    table.add_column("Profile", style="yellow")
    table.add_column("Combos", style="blue")
    table.add_column("Best Params Hash", style="white")

    for r in runs:
        table.add_row(
            r["id"][:8],
            r["created_at"][:19],
            r["alpha_name"],
            r["profile"],
            str(r["combinations"]),
            str(r.get("best_params_hash") or "-"),
        )
    console.print(table)


def _render_run_show(
    run_id: str, page: int, page_size: int, objective: str, min_trades: Optional[int], database: str
):
    store = SnapshotStore(db_path=database)
    run = store.get_run(run_id)
    if not run:
        console.print(f"[red]Error: Run '{run_id}' not found in {database}.[/]")
        raise typer.Exit(1)

    total_steps = store.count_run_steps(run_id=run_id, min_trades=min_trades)
    total_pages = max(1, math.ceil(total_steps / page_size))
    page = max(1, min(page, total_pages))
    offset = (page - 1) * page_size

    steps = store.get_run_steps(
        run_id=run_id, limit=page_size, offset=offset, objective=objective, min_trades=min_trades
    )

    console.print(
        f"[bold cyan]Master Run:[/] {run['id']} | [bold green]Alpha:[/] {run['alpha_name']} | [yellow]Profile:[/] {run['profile']}"
    )
    console.print(
        f"Total Combinations: {run['combinations']} | Objective: {run['objective']} | Date: {run['created_at']}"
    )

    table = Table(title=f"Simulation Steps (Page {page}/{total_pages} - Total {total_steps} steps)")
    table.add_column("Rank", style="cyan")
    table.add_column("Sharpe", style="green")
    table.add_column("CAGR (%)", style="green")
    table.add_column("MDD (%)", style="red")
    table.add_column("WinRate (%)", style="blue")
    table.add_column("Trades", style="white")
    table.add_column("Secs", style="magenta")
    table.add_column("Parameters", style="yellow")

    for s in steps:
        r = str(s.get("rank") or "-")
        sh = f"{s.get('sharpe_ratio') or 0.0:>6.2f}"
        cagr = f"{(s.get('cagr') or 0.0) * 100:>7.2f}"
        mdd = f"{(s.get('max_drawdown') or 0.0) * 100:>6.2f}"
        wr = f"{(s.get('win_rate') or 0.0) * 100:>6.2f}"
        tr = str(s.get("trades") or 0)
        secs = f"{s.get('seconds') or 0.0:.3f}s"
        p = s.get("params_json", "{}")
        table.add_row(r, sh, cagr, mdd, wr, tr, secs, p)

    console.print(table)


@runs_app.command("list")
def runs_list(
    alpha: Optional[str] = typer.Option(
        None, "--alpha", "-a", help="Filter by alpha strategy name."
    ),
    profile: Optional[str] = typer.Option(
        None, "--profile", "-p", help="Filter by market profile."
    ),
    page: int = typer.Option(1, "--page", help="Page number (1-indexed)."),
    page_size: int = typer.Option(10, "--page-size", "--limit", help="Number of records per page."),
    database: str = typer.Option(DEFAULT_DB_PATH, "--database", help="SQLite snapshots DB path."),
):
    """List historical simulation runs with filtering and pagination."""
    _render_runs_list(alpha, profile, page, page_size, database)


@runs_app.command("show")
def runs_show(
    run_id: str = typer.Argument(..., help="Master Run ID to inspect."),
    page: int = typer.Option(1, "--page", help="Page number for steps (1-indexed)."),
    page_size: int = typer.Option(10, "--page-size", "--limit", help="Steps per page."),
    objective: str = typer.Option("sharpe_ratio", "--objective", "-o", help="Ranking sort metric."),
    min_trades: Optional[int] = typer.Option(
        None, "--min-trades", help="Filter steps by minimum executed trades."
    ),
    database: str = typer.Option(DEFAULT_DB_PATH, "--database", help="SQLite snapshots DB path."),
):
    """Show details and paginated parameter steps for a simulation run."""
    _render_run_show(run_id, page, page_size, objective, min_trades, database)


# Aliases under history command
@history_app.command("list")
def history_list_alias(
    alpha: Optional[str] = typer.Option(
        None, "--alpha", "-a", help="Filter by alpha strategy name."
    ),
    page: int = typer.Option(1, "--page", help="Page number."),
    page_size: int = typer.Option(10, "--page-size", help="Items per page."),
    database: str = typer.Option(DEFAULT_DB_PATH, "--database", help="SQLite DB path."),
):
    _render_runs_list(alpha, None, page, page_size, database)


@history_app.command("show")
def history_show_alias(
    run_id: str = typer.Argument(..., help="Run ID to inspect."),
    top: int = typer.Option(10, "--top", help="Top steps to display."),
    database: str = typer.Option(DEFAULT_DB_PATH, "--database", help="SQLite DB path."),
):
    _render_run_show(
        run_id, page=1, page_size=top, objective="sharpe_ratio", min_trades=None, database=database
    )


# =============================================================================
# Alphas Catalog Subcommands (List, Inspect)
# =============================================================================
@alphas_app.command("list")
def alphas_list(
    strategy: Optional[str] = typer.Option(
        None, "--strategy", "-s", help="Optional strategy file to inspect."
    ),
):
    """List registered alpha strategies and their parameter signatures."""
    if strategy:
        _load_strategy_file(strategy)

    catalog = list_alphas()
    if not catalog:
        console.print("[yellow]No registered alphas found. Pass --strategy to inspect a file.[/]")
        return

    table = Table(title="Registered Alpha Strategies Catalog")
    table.add_column("Alpha Name", style="bold green")
    table.add_column("Description", style="white")
    table.add_column("Default Parameters", style="yellow")

    for a in catalog:
        table.add_row(
            a["name"],
            a["description"] or "-",
            str(a["default_params"]),
        )
    console.print(table)


# =============================================================================
# Data Inspection
# =============================================================================
@data_app.command("inspect")
def data_inspect(file: str = typer.Argument(..., help="Path to Parquet data file.")):
    """Inspect Parquet market data schema, row counts, and date range."""
    path = Path(file)
    if not path.exists():
        console.print(f"[red]File not found: {path}[/]")
        raise typer.Exit(1)

    pdf = pl.read_parquet(path)
    table = Table(title=f"Data Inspection: {path.name}")
    table.add_column("Property", style="cyan")
    table.add_column("Value", style="green")

    table.add_row("Rows", str(pdf.height))
    table.add_row("Columns", str(pdf.width))
    table.add_row("Column Names", ", ".join(pdf.columns))

    if "datetime" in pdf.columns:
        d_min = str(pdf["datetime"].min())
        d_max = str(pdf["datetime"].max())
        table.add_row("Date Range", f"{d_min} to {d_max}")

    if "symbol" in pdf.columns:
        n_syms = pdf["symbol"].n_unique()
        table.add_row("Unique Symbols", str(n_syms))

    console.print(table)


# =============================================================================
# Market Profiles Management (Built-in & Custom)
# =============================================================================
@profiles_app.command("list")
def profiles_list():
    """List all available market profiles (built-in and discovered custom profiles)."""
    profs = list_profiles()
    table = Table(title="Available Market Profiles")
    table.add_column("Market ID", style="bold green")
    table.add_column("Mode", style="cyan")
    table.add_column("Short", style="magenta")
    table.add_column("Settlement", style="magenta")
    table.add_column("Board Lot", style="yellow")
    table.add_column("Price Band", style="blue")
    table.add_column("Tax (bps)", style="red")
    table.add_column("Taker (bps)", style="white")
    table.add_column("Margin", style="white")
    table.add_column("Source", style="dim")

    for p in profs:
        band_str = f"±{p.price_band_pct * 100:.1f}%" if p.price_band_pct else "None"
        margin_str = f"{p.initial_margin_pct * 100:.0f}%"
        source_label = "built-in" if p.source == "built-in" else Path(p.source).name
        table.add_row(
            p.market_id,
            p.position_mode,
            "Yes" if p.allow_short else "No",
            f"T+{p.settlement_days}",
            str(p.board_lot),
            band_str,
            f"{p.tax_on_sell_bps:.0f}",
            f"{p.taker_fee_bps:.0f}",
            margin_str,
            source_label,
        )
    console.print(table)


@profiles_app.command("show")
def profiles_show(
    profile: str = typer.Argument(
        ..., help="Market profile identifier (e.g. 'vn_stock_hsx') or file path."
    ),
):
    """Show detailed parameters and trading sessions for a market profile."""
    try:
        p = get_profile(profile)
    except Exception as e:
        console.print(f"[red]Error: {e}[/]")
        raise typer.Exit(1)

    table = Table(title=f"Market Profile: {p.market_id}")
    table.add_column("Parameter", style="cyan")
    table.add_column("Configured Value", style="green")

    table.add_row("Market ID", p.market_id)
    table.add_row("Position / Direction Mode", p.position_mode)
    table.add_row("Short Selling Allowed", str(p.allow_short))
    table.add_row("Settlement Delay", f"T+{p.settlement_days} trading days")
    table.add_row("Board Lot Sizing", f"{p.board_lot} shares / contracts")
    table.add_row(
        "Price Band Limit", f"±{p.price_band_pct * 100:.1f}%" if p.price_band_pct else "None"
    )
    table.add_row(
        "Withholding Tax on Sell", f"{p.tax_on_sell_bps} bps ({p.tax_on_sell_bps / 100:.2f}%)"
    )
    table.add_row("Maker Fee (Passive)", f"{p.maker_fee_bps} bps")
    table.add_row("Taker Fee (Aggressive)", f"{p.taker_fee_bps} bps")
    table.add_row(
        "Initial Margin Requirement",
        f"{p.initial_margin_pct * 100:.1f}% (leverage ~{1 / p.initial_margin_pct:.1f}x)",
    )
    table.add_row("Daily Trading Sessions", ", ".join(p.trading_sessions))
    table.add_row("Profile Source", p.source)

    console.print(table)


@profiles_app.command("validate")
def profiles_validate(
    file: str = typer.Argument(..., help="Path to custom profile YAML/JSON file."),
):
    """Validate a custom profile file against the required setup schema."""
    p_path = Path(file)
    if not p_path.exists():
        console.print(f"[red]Error: File not found: {p_path}[/]")
        raise typer.Exit(1)

    try:
        prof = load_profile_file(p_path)
        console.print(f"[bold green]✓ Profile '{prof.market_id}' is valid and ready to use![/]")
        console.print(f"  • Source: {p_path.resolve()}")
        console.print(
            f"  • Rules: Mode={prof.position_mode}, Short={prof.allow_short}, T+{prof.settlement_days}, Lot={prof.board_lot}, Margin={prof.initial_margin_pct * 100:.0f}%"
        )
    except ProfileValidationError as e:
        console.print(f"[bold red]✗ Custom profile validation failed for {p_path}:[/]")
        console.print(f"[red]{e}[/]")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[bold red]✗ Could not parse profile file: {e}[/]")
        raise typer.Exit(1)


@profiles_app.command("init")
def profiles_init(
    output: str = typer.Option(
        "profiles/my_custom_profile.yaml", "--output", "-o", help="Path to save starter template."
    ),
):
    """Scaffold a starter template for a custom market profile YAML."""
    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    template = """# ==============================================================================
# VectorTrading Custom Market Profile Definition
# ==============================================================================
# All fields below are strictly validated against required types and bounds.

market_id: "MY_CUSTOM_EXCHANGE"        # Unique alphanumeric identifier (letters, numbers, _, -)
allow_short: false                     # Boolean: true if short selling is permitted, false otherwise
position_mode: "long_only"             # Mode: long_only, short_only, long_short, or long_short_balanced
settlement_days: 2.0                   # Float >= 0.0: delay before purchased shares can be sold (e.g. 0.0 for T+0, 2.0 for T+2)
board_lot: 10                          # Integer >= 1: order rounding unit (e.g. 100 in Vietnam, 1 in US)
price_band_pct: 0.10                   # Optional float in range [0.01, 1.0] (e.g. 0.10 for +/- 10% daily band), or null
tax_on_sell_bps: 10.0                  # Float >= 0.0: withholding tax on gross sale value in basis points (10 bps = 0.1%)
maker_fee_bps: 5.0                     # Float >= 0.0: broker/exchange fee for passive limit orders in basis points
taker_fee_bps: 10.0                    # Float >= 0.0: broker/exchange fee for aggressive market orders in basis points
initial_margin_pct: 1.0                # Float in range (0.0, 1.0]: 1.0 for cash equity (100%), 0.20 for 5x leverage
trading_sessions:                      # Non-empty list of daily trading sessions in 'HH:MM-HH:MM' format
  - "09:00-11:30"
  - "13:00-15:00"
"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(template)

    console.print(f"[green]✓ Created custom profile template at:[/] {out_path}")
    console.print(f"[cyan]Validate anytime with:[/] pbt profiles validate {out_path}")


# =============================================================================
# Thin API Server (Exposes CLI core capabilities via REST/WS, no custom logic)
# =============================================================================
@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host address."),
    port: int = typer.Option(8080, "--port", help="Bind port number."),
    open_browser: bool = typer.Option(False, "--open", help="Open web UI in browser."),
):
    """Start thin API server exposing core engine and SQLite via REST/WS."""
    import uvicorn

    console.print(
        f"[bold green]Starting VectorTrading Thin API Server on http://{host}:{port}...[/]"
    )
    if open_browser:
        import webbrowser

        webbrowser.open(f"http://{host}:{port}")
    uvicorn.run("vector_trading.server.app:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
