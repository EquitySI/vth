"""Option types and helpers shared by the command modules."""

import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli.runner import Env
from vector_trading.errors import ConfigError

#: Metrics that are fractions and print as percentages.
PERCENT_METRICS = {
    "total_return",
    "annual_return",
    "annualized_return",
    "max_drawdown",
    "volatility",
    "annual_volatility",
    "win_rate",
    "avg_gross_exposure",
    "avg_net_exposure",
    "cagr",
}


#: Percent metrics that can be negative and print with a sign.
SIGNED_METRICS = {"total_return", "annual_return", "annualized_return", "cagr"}


def parse_params(items: list[str] | None) -> dict[str, Any]:
    """``name=value`` options as a dict; values are JSON when they parse, text otherwise."""
    params: dict[str, Any] = {}
    for item in items or []:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            raise ConfigError(
                f"parameter '{item}' must look like name=value. Example: lookback=20."
            )
        try:
            params[key.strip()] = json.loads(raw)
        except json.JSONDecodeError:
            params[key.strip()] = raw
    return params


#: Who may name a file for the reads :func:`local_file` limits: only the person at the terminal.
_NOT_LOCAL_FILE = (
    "the gateway, the server and its jobs, bots, the phone and programs that start vth "
    "cannot name a file here."
)


def local_file(value: str, label: str, form: str, fix: str) -> None:
    """Refuse to read the file ``value`` names unless a person typed it on this terminal.

    It is runner's caller check (``runner._typed_local``): no gateway call, no ``VT_BOT_ID``,
    this process's own command line in the foreground of its terminal, and ``value`` typed in
    this process's argv as a word of its own (so ``--opt=VALUE`` is refused). The file is not
    touched before this check, so the error is the same whether it exists or not.
    """
    from vector_trading.cli import runner

    if runner._typed_local((value,)):
        return
    raise ConfigError(
        f"{label} names a file only on a command a person types on their own terminal, as "
        f"{label} {form}; {_NOT_LOCAL_FILE} {fix}"
    )


def local_program_setting(
    command: str, option: str, short: str | None, values: list[str], fix: str
) -> None:
    """Refuse a setting that chooses a program vth runs, or words of its command line, unless a
    person typed every value on this terminal (``runner._typed_local``, #459).

    ``values`` are the values given to ``option`` (short form ``short``); each must be in this
    process's argv as its own word, as ``OPTION=VALUE`` or as the short form joined to it. The
    gateway (web), the server and its jobs, a program that starts vth (desktop), bots and the
    phone are refused before anything is stored or run; the message repeats no value. A
    program of the same user with its own pseudo-terminal still passes (Spec 31 section 4.2).
    """
    from vector_trading.cli import runner

    for value in values:
        forms = [value, f"{option}={value}"]
        if short is not None:
            forms.append(f"{short}{value}")
        if not runner._typed_local(tuple(forms)):
            raise ConfigError(
                f"{command} {option} chooses a program vth runs or its arguments, so it and the "
                f"other options of that kind work only on a command a person types on their own "
                f"terminal; the gateway, the web and desktop apps, the server and its jobs, "
                f"bots, the phone and programs that start vth cannot set them. {fix}"
            )


def _option_file(env: Env, value: str, label: str) -> None:
    """The caller check of an ``@file`` given to ``label``, for every command."""
    local_file(value, label, "@FILE", "Pass the value as JSON text, or as - on standard input.")


def local_file_text(env: Env, value: str, label: str) -> str:
    """The text of a file argument: ``-`` is standard input; a path is read only on a local
    call (:func:`local_file`), checked before the path is touched."""
    if value == "-":
        return env.stdin_text()
    local_file(value, label, "FILE", "Pass the file as - on standard input.")
    try:
        return Path(value).read_text()
    except OSError as exc:
        raise ConfigError(f"cannot read {value}: {exc}") from exc


def json_arg(env: Env, value: str | None, label: str) -> Any:
    """A JSON value given inline, as ``@file`` or as ``-`` (standard input).

    An ``@file`` is read only on a local call (:func:`_option_file`).
    """
    if value is None:
        return None
    if value.startswith("@"):
        _option_file(env, value, label)
    try:
        if value == "-":
            return json.loads(env.stdin_text())
        if value.startswith("@"):
            return json.loads(Path(value[1:]).read_text())
        return json.loads(value)
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(
            f"{label} is not valid JSON ({exc}). Pass JSON text, @file.json or - for stdin."
        ) from exc


def text_arg(env: Env, value: str) -> str:
    """Text given as ``@file`` or ``-`` (standard input)."""
    if value == "-":
        return env.stdin_text()
    if value.startswith("@"):
        try:
            return Path(value[1:]).read_text()
        except OSError as exc:
            raise ConfigError(f"cannot read {value[1:]}: {exc}") from exc
    return value


def csv(value: str | None) -> list[str] | None:
    """``a,b,c`` as a list (``None`` stays ``None``)."""
    if value is None:
        return None
    return [part.strip() for part in value.split(",") if part.strip()]


# -- the options of a run ------------------------------------------------------------------------

Alpha = Annotated[str | None, typer.Option("--alpha", "-a", help="Alpha name.")]
Source = Annotated[
    str | None,
    typer.Option("--source", "-s", help="An alpha file (or - for stdin) to run without saving."),
]
Dataset = Annotated[
    str | None,
    typer.Option("--dataset", "-d", help="Dataset id (default: the alpha's own data recipe)."),
]
Profile = Annotated[str, typer.Option("--profile", "-p", help="Market profile id.")]
Param = Annotated[
    list[str] | None, typer.Option("--param", "-P", help="Alpha parameter name=value (repeat).")
]
From = Annotated[str | None, typer.Option("--from", help="First bar, YYYY-MM-DD or ISO.")]
To = Annotated[str | None, typer.Option("--to", help="Last bar, YYYY-MM-DD or ISO.")]
Since = Annotated[
    str | None, typer.Option("--since", help="From this UTC date or date and time (created).")
]
Until = Annotated[
    str | None, typer.Option("--until", help="To this UTC date (the whole day) or date and time.")
]
Symbols = Annotated[str | None, typer.Option("--symbols", help="Comma-separated symbols.")]
Interval = Annotated[
    str | None,
    typer.Option(
        "--interval", help="Bar interval of the data, such as 1d or 60m (default: inferred)."
    ),
]
UnsafeImports = Annotated[
    bool,
    typer.Option(
        "--unsafe-imports",
        help="Turn the strategy import check off (only on a command you type yourself).",
    ),
]
Config = Annotated[
    str | None, typer.Option("--config", help="Backtest config as JSON, @file or - (stdin).")
]
RiskArg = Annotated[
    str | None, typer.Option("--risk", help="Risk config as JSON, @file.json or YAML file.")
]
Sectors = Annotated[
    str | None, typer.Option("--sectors", help="Symbol to sector map as JSON or @file.")
]
Instruments = Annotated[
    str | None,
    typer.Option(
        "--instruments",
        help="Instruments table, CSV or Parquet: symbol and any of sector, lot_size, min_qty, "
        "min_notional.",
    ),
]
InitialCash = Annotated[float | None, typer.Option("--initial-cash")]
FillAt = Annotated[str | None, typer.Option("--fill-at", help="NEXT_OPEN or NEXT_CLOSE.")]
Slippage = Annotated[float | None, typer.Option("--slippage-bps")]
PositionMode = Annotated[
    str | None,
    typer.Option("--position-mode", help="LONG_ONLY, SHORT_ONLY, LONG_SHORT, LONG_SHORT_BALANCED."),
]
MaxGross = Annotated[float | None, typer.Option("--max-gross-leverage")]
MaxAsset = Annotated[float | None, typer.Option("--max-asset-weight")]
MaxSector = Annotated[float | None, typer.Option("--max-sector-weight")]
StopLoss = Annotated[float | None, typer.Option("--stop-loss", help="0.05 = 5% against entry.")]
TakeProfit = Annotated[float | None, typer.Option("--take-profit", help="0.15 = 15% in favour.")]
Trailing = Annotated[float | None, typer.Option("--trailing-stop", help="0.04 = 4% from the best.")]
AtrStop = Annotated[float | None, typer.Option("--atr-stop", help="ATR multiple from the best.")]
Holding = Annotated[int | None, typer.Option("--max-holding-bars")]
Cooldown = Annotated[int | None, typer.Option("--stop-cooldown-bars")]
StopExec = Annotated[str | None, typer.Option("--stop-execution", help="INTRABAR or NEXT_BAR.")]
MaxDd = Annotated[float | None, typer.Option("--max-drawdown", help="Halt at this drawdown.")]
DailyLoss = Annotated[float | None, typer.Option("--daily-loss", help="Pause for the day.")]

_RISK_FLAGS = {
    "position_mode": "position_mode",
    "max_gross_leverage": "max_gross_leverage",
    "max_asset_weight": "max_asset_weight",
    "max_sector_weight": "max_sector_weight",
    "stop_loss": "stop_loss_pct",
    "take_profit": "take_profit_pct",
    "trailing_stop": "trailing_stop_pct",
    "atr_stop": "atr_stop_mult",
    "max_holding_bars": "max_holding_bars",
    "stop_cooldown_bars": "stop_cooldown_bars",
    "stop_execution": "stop_execution",
    "max_drawdown": "max_portfolio_dd_pct",
    "daily_loss": "daily_loss_limit_pct",
}


def read_mapping(env: Env, value: str | None, label: str) -> dict[str, Any]:
    """A mapping from JSON text, ``@file.json``, ``@file.yaml`` or ``-``; an ``@file`` only on a
    local call (:func:`_option_file`)."""
    if value is None:
        return {}
    if value.startswith("@") and value.lower().endswith((".yaml", ".yml")):
        import yaml

        _option_file(env, value, label)
        try:
            loaded = yaml.safe_load(Path(value[1:]).read_text())
        except (OSError, yaml.YAMLError) as exc:
            raise ConfigError(f"{label}: cannot read {value[1:]}: {exc}") from exc
    else:
        loaded = json_arg(env, value, label)
    if not isinstance(loaded, dict):
        raise ConfigError(f"{label} must be an object (key: value pairs).")
    return loaded


#: Who may name an instruments table: only the person at the terminal (as an outside --profile).
_NOT_LOCAL = (
    "the gateway, the server and its jobs, bots, the phone and programs that start vth "
    "cannot name an instruments table."
)


def local_instruments(env: Env, path: str, experiment: str | None = None) -> None:
    """Refuse the instruments table ``path`` unless a person typed it on this terminal.

    It reuses runner's check for an outside ``--profile`` (``runner._typed_profile``): no
    gateway call, no ``VT_BOT_ID``, this process's own command line in the foreground of its
    terminal, and the value typed in this process's argv as a word of its own. For the flag,
    that value is ``path``; for the experiment key it is the experiment file given to
    ``--config``. The file is not touched before this check, so the error is the same whether
    it exists or not.
    """
    from vector_trading.cli import runner

    value = path if experiment is None else experiment
    if runner._typed_profile(env.command, {"profile": value}) == value:
        return
    if experiment is not None:
        raise ConfigError(
            "the experiment key 'instruments' is read only when a person types --config FILE "
            f"on their own terminal; {_NOT_LOCAL}"
        )
    raise ConfigError(
        "--instruments is read only on a command a person types on their own terminal, as "
        f"--instruments PATH; {_NOT_LOCAL}"
    )


def _local_source(source: str, experiment: str | None) -> None:
    """Refuse the alpha file ``source`` unless a person typed it (or, for the experiment key
    ``source``, the experiment file given to ``--config``) on this terminal."""
    if experiment is None:
        local_file(
            source,
            "--source",
            "FILE",
            "Pass the source as --source - on standard input, or run a saved alpha with --alpha.",
        )
        return
    from vector_trading.cli import runner

    if runner._typed_local((experiment,)):
        return
    raise ConfigError(
        "the experiment key 'source' is read only when a person types --config FILE on their "
        f"own terminal; {_NOT_LOCAL_FILE} Pass the alpha with the experiment key 'alpha'."
    )


#: The commands whose run may turn the import check off (Spec 13 section 4.1).
UNSAFE_IMPORT_COMMANDS = frozenset({"backtest", "check", "optimize"})


def unsafe_imports(env: Env, flag: bool) -> bool:
    """True when this run turns the strategy import check off (Spec 11 section 4).

    ``--unsafe-imports`` or ``VT_UNSAFE_IMPORTS=1`` count only on a command of
    :data:`UNSAFE_IMPORT_COMMANDS` a person typed on their own terminal: no gateway call, no
    ``VT_BOT_ID``, this process in the foreground of its terminal (``runner._typed_local``).
    The flag from any other caller is refused; the environment from any other caller is
    ignored, so the check stays on for the gateway, the server, the phone, bots and programs
    that start vth.
    """
    from vector_trading.cli import runner
    from vector_trading.host import registry

    if env.command not in UNSAFE_IMPORT_COMMANDS:
        return False
    if flag:
        if runner._typed_local(("--unsafe-imports",)):
            registry._grant_unsafe_imports()
            return True
        raise ConfigError(
            "--unsafe-imports works only on a command a person types on their own terminal; "
            "the gateway, the server and its jobs, bots, the phone and programs that start vth "
            "cannot turn the import check off. Remove the flag and import only vector_trading, "
            "math, typing or __future__."
        )
    if os.environ.get("VT_UNSAFE_IMPORTS") != "1":
        return False
    if runner._CALL.get() is not None or os.environ.get("VT_BOT_ID"):
        return False
    if not runner._leads_terminal():
        return False
    registry._grant_unsafe_imports()
    return True


def run_request(
    env: Env,
    *,
    alpha: str | None,
    source: str | None,
    dataset: str | None,
    profile: str,
    param: list[str] | None,
    start: str | None,
    end: str | None,
    symbols: str | None,
    config: str | None,
    risk: str | None,
    sectors: str | None,
    initial_cash: float | None = None,
    fill_at: str | None = None,
    slippage_bps: float | None = None,
    flags: dict[str, Any] | None = None,
    instruments: str | None = None,
    instruments_from: str | None = None,
    source_from: str | None = None,
    unsafe: bool = False,
    interval: str | None = None,
) -> dict[str, Any]:
    """The request dict the services take, from the options of a run command.

    ``instruments_from`` and ``source_from`` are the experiment file an ``instruments`` or
    ``source`` key came from (None for the flag). The instruments table, the alpha file and
    every ``@file`` are read only on a local call (:func:`local_instruments`,
    :func:`local_file`); all of them are checked before any file is read. ``unsafe`` is the
    ``--unsafe-imports`` flag; a run that turns the import check off (:func:`unsafe_imports`)
    has ``unsafe_imports: True`` in its request, which is stored with the run. ``interval`` is
    the ``--interval`` flag: the bar interval the panel takes instead of the inferred one.
    """
    if not alpha and source is None:
        raise ConfigError("name an alpha with --alpha, or an alpha file with --source.")
    off = unsafe_imports(env, unsafe)
    if instruments is not None:
        local_instruments(env, instruments, instruments_from)
    if source is not None and source != "-":
        _local_source(source, source_from)
    for label, given in (("--config", config), ("--risk", risk), ("--sectors", sectors)):
        if given is not None and given.startswith("@"):
            _option_file(env, given, label)
    cfg = read_mapping(env, config, "--config")
    for key, value in (
        ("initial_cash", initial_cash),
        ("fill_at", fill_at),
        ("slippage_bps", slippage_bps),
    ):
        if value is not None:
            cfg[key] = value
    risk_cfg = read_mapping(env, risk, "--risk")
    for flag, key in _RISK_FLAGS.items():
        value = (flags or {}).get(flag)
        if value is not None:
            risk_cfg[key] = value
    request: dict[str, Any] = {
        "alpha": alpha,
        "dataset": dataset,
        "profile": profile,
        "params": parse_params(param),
        "config": cfg,
        "risk": risk_cfg,
    }
    if off:
        request["unsafe_imports"] = True
    if source is not None:
        try:
            request["source"] = env.stdin_text() if source == "-" else Path(source).read_text()
        except OSError as exc:
            raise ConfigError(f"cannot read {source}: {exc}") from exc
    window = {"from": start, "to": end, "symbols": csv(symbols)}
    if any(v is not None for v in window.values()):
        request["range"] = window
    if interval is not None:
        request["interval"] = interval
    if sectors is not None:
        request["sectors"] = read_mapping(env, sectors, "--sectors")
    if instruments is not None:
        from vector_trading.services.instruments import read_instruments

        request["instruments"] = read_instruments(instruments)
    return request


def created_bound(value: str, flag: str, *, end: bool = False) -> str:
    """A ``--since`` or ``--until`` DATE as the ``created`` text of a run it compares with, in
    UTC (``YYYY-MM-DDTHH:MM:SSZ``).

    A date is the first second of that UTC day, or with ``end`` its last second, so a day given
    to ``--until`` is included whole. A date and time needs its offset (``Z`` or ``+HH:MM``).
    """
    try:
        day = date.fromisoformat(value)
    except ValueError:
        pass
    else:
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        moment = start + timedelta(days=1, seconds=-1) if end else start
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        found = None
    if found is None or found.tzinfo is None:
        raise ConfigError(
            f"{flag} '{value}' is not a date (2026-01-31) or a date and time with its offset "
            "(2026-01-31T09:00:00Z)."
        )
    return found.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
