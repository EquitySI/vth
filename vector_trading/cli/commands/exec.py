"""``exec``: one parent order sliced by an executor and sent through the connector service.
``exec profiles`` is ``exec_profiles.py``.

Spec 35 section 13. This module parses the flags, derives the parent id, builds the runtime and
renders its ``vt.exec.run.v1`` report. It owns no guard, no clock policy and no algorithm: the
service keeps the live guard and the audit, the runtime keeps the plan and the journal, and
``--dry-run`` is the default. ``--live`` is the only switch that sends, and it reaches
``ConnectorService.submit`` unchanged.

The command does not use ``from __future__ import annotations``: Typer reads the real annotation
objects, and this module is imported by ``vth --help``.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import exec_orders, exec_profiles
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

exec_app = typer.Typer(
    help=(
        "Execution: slice a parent order and send it through the connector service, and the "
        "execution profiles."
    ),
    no_args_is_help=True,
)

#: The binding support sentence Spec 35 section 13 requires in the help. It names the half, not the
#: venue: the flag is per environment.
_TOUCH_SOURCES = (
    "The algorithm 'best-bid-ask' of the plugin equitysi/best-bid-ask needs the half serving the "
    "account's environment to declare capabilities.supports_quote; 'vth connectors show <id> "
    "--json' reports it under capabilities. A SANDBOX or LIVE half without the flag refuses with "
    "EXEC_NO_QUOTE and submits nothing."
)

#: Spec 44 section 12. With one in force the flags of the plan are refused.
_PROFILE_HELP = (
    "Follow an execution profile (vth exec profiles list), or none. Without it the one picked for "
    "the account counts (vth exec profiles use). It sets the algorithm and the times itself."
)

_PARENT_ID = re.compile(r"^[a-z0-9-]{1,32}$")
_INTERVAL = re.compile(r"^([0-9]+)([smhd]?)$", re.IGNORECASE)
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def _clock() -> datetime:
    """Wall-clock UTC: the one reading the service, the runtime and the report share."""
    return datetime.now(UTC)


async def _sleep_until(at: datetime) -> None:
    """The runtime's sleeper; a test replaces it with a fake clock and never sleeps."""
    import asyncio

    delay = (at - _clock()).total_seconds()
    if delay > 0:
        await asyncio.sleep(delay)


def _instant(text: str, flag: str) -> datetime:
    """An ISO-8601 instant as aware UTC; naive input is UTC, sub-second input is refused."""
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ConfigError(
            f"{flag} '{text}' is not an ISO-8601 datetime. "
            "Example: --window 2026-01-05T09:00:00Z/2026-01-05T10:00:00Z."
        ) from None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    value = value.astimezone(UTC)
    if value.microsecond:
        raise ConfigError(f"{flag} '{text}' has sub-second precision; use whole seconds.")
    return value


def _window(text: str) -> tuple[datetime, datetime]:
    """``START/END`` as two aware UTC instants."""
    start_text, separator, end_text = text.partition("/")
    if not separator or not start_text or not end_text:
        raise ConfigError(
            f"--window '{text}' must be START/END, for example "
            "2026-01-05T09:00:00Z/2026-01-05T10:00:00Z."
        )
    return _instant(start_text, "--window start"), _instant(end_text, "--window end")


def _interval(text: str) -> timedelta:
    """``--interval`` as a positive whole number of seconds: ``30m``, ``90s``, ``1h`` or ``300``."""
    match = _INTERVAL.fullmatch(text.strip())
    if match is None:
        raise ConfigError(
            f"--interval '{text}' is not <n>s, <n>m, <n>h, <n>d or a whole number of seconds."
        )
    count = int(match.group(1))
    if count <= 0:
        raise ConfigError(f"--interval '{text}' must be positive.")
    return timedelta(seconds=count * _UNIT_SECONDS[match.group(2).lower()])


def _decimal(text: str, flag: str) -> Decimal:
    """A finite decimal from a flag; a float never enters the model."""
    try:
        value = Decimal(text)
    except (ArithmeticError, ValueError):
        raise ConfigError(f"{flag} '{text}' is not a decimal number.") from None
    if not value.is_finite():
        raise ConfigError(f"{flag} '{text}' must be finite.")
    return value


def param_options(algo: Any, items: list[str] | None, given: Mapping[str, Any]) -> dict[str, Any]:
    """``--param KEY=VALUE`` as options the algorithm declares, checked before anything is planned.

    The ``name=value`` form and its ``CONFIG_ERROR`` are the shared ``--param`` ones
    (``common.parse_params``). A value is read by the kind ``options_schema`` declares: an
    ``int`` as a JSON integer, a ``decimal``, ``str`` or ``enum`` as its text. An unknown key, a
    value of another kind, an empty value, a decimal that is not finite and a key given twice
    (in ``--param`` or also by its own flag, ``given``) are ``EXEC_PARAM`` naming the option. So is
    a flag of ``given`` that the algorithm does not declare. A value's range is the algorithm's own
    ``validate``, which the runtime calls before the plan.
    """
    from vector_trading.cli.commands.common import parse_params
    from vector_trading.services.execution import ExecutionParam
    from vector_trading.services.execution.algos.common import parse_options

    name = algo.name
    schema: Mapping[str, str] = algo.options_schema
    found: dict[str, Any] = {}
    for item in items or []:
        raw = item.partition("=")[2]
        try:
            ((key, value),) = parse_params([item]).items()
        except ValueError:  # an integer too long for ``json.loads``; the kind check refuses it
            key, value = item.partition("=")[0].strip(), raw
        details = {"field": key, "value": raw}
        if key in found or key in given:
            raise ExecutionParam(
                f"option '{key}' of '{name}' is given more than once; give it once, as --param "
                "or as its own flag.",
                details=details,
            )
        if not raw:
            raise ExecutionParam(
                f"option '{key}' of '{name}' needs a value: --param {key}=VALUE.", details=details
            )
        found[key] = value if schema.get(key) == "int" else raw
    for key, parsed in parse_options(name, schema, {**given, **found}).items():
        if isinstance(parsed, Decimal) and not parsed.is_finite():
            raise ExecutionParam(
                f"option '{key}' of '{name}' must be a finite decimal.",
                details={"field": key, "value": found.get(key, str(parsed))},
            )
    return found


def _iso(value: datetime) -> str:
    """The canonical form of a window instant (Spec 35 section 7)."""
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _derive_parent_id(
    *,
    account: str,
    symbol: str,
    side: str,
    qty: Decimal,
    limit_price: Decimal | None,
    start: datetime,
    end: datetime,
    interval: timedelta | None,
    algo: str,
    options: dict[str, Any],
) -> str:
    """``x-<sha256(canonical parent)[:12]>``; the same command repeats the same id."""
    canonical = {
        "account": account,
        "symbol": symbol,
        "side": side,
        "qty": str(qty),
        "limit_price": None if limit_price is None else str(limit_price),
        "window": {
            "start": _iso(start),
            "end": _iso(end),
            "interval": None if interval is None else int(interval.total_seconds()),
        },
        "algo": algo,
        "options": options,
    }
    text = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "x-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _check_parent_id(parent_id: str | None) -> None:
    if parent_id is not None and not _PARENT_ID.fullmatch(parent_id):
        raise ConfigError(f"--parent-id '{parent_id}' must match [a-z0-9-]{{1,32}}.")


def _market_source(service: Any, settings: Any, max_quote_age_seconds: int) -> Any:
    """The production market source; a test replaces it with a scripted one."""
    from vector_trading.services.execution import CoreSource

    return CoreSource(service, settings, max_quote_age_seconds=max_quote_age_seconds)


def _touch_warning(
    service: Any, parent: Any, report: Mapping[str, Any] | None = None
) -> str | None:
    """The support sentence of an algorithm that needs the touch, for the environment the service
    resolved (Spec 35 §9).

    The flag is per half, not per venue: a LIVE account whose half does not set
    ``supports_quote`` is refused with ``EXEC_NO_QUOTE`` even when the venue's core SANDBOX half
    serves a touch. The warning names that environment so the refusal is not blamed on the venue.
    A run whose ``report`` ends with ``EXEC_NO_QUOTE`` on a half that sets the flag gets none:
    the reason says what was missing, and "reads that half's published touch" would deny it.
    It never raises: the report of the run is worth more than this sentence.
    """
    from vector_trading.services.execution import ExecutionError, get_algo
    from vector_trading.services.execution.algos import needs_touch

    try:
        if not needs_touch(get_algo(parent.algo)):
            return None
    except ExecutionError:
        return None
    document = service.get_account(parent.account)
    environment = str(document.get("environment") or "?")
    if service.supports_quote(parent.account):
        errors = (report or {}).get("errors") or ()
        if any(error.get("code") == "EXEC_NO_QUOTE" for error in errors):
            return None
        return (
            f"The {environment} half serving '{parent.account}' declares supports_quote; "
            f"{parent.algo} reads that half's published touch."
        )
    return (
        f"The {environment} half serving '{parent.account}' does not declare supports_quote, so "
        f"{parent.algo} refuses with EXEC_NO_QUOTE and submits nothing. 'vth connectors show "
        "<id> --json' reports the flag under capabilities."
    )


async def _advance(
    env: Env,
    service: Any,
    parent: Any,
    *,
    dry_run: bool,
    max_quote_age_seconds: int,
) -> tuple[dict[str, Any], str | None]:
    """Build the runtime over this service and advance one parent; return the support warning."""
    from vector_trading.services.execution import ExecutionRuntime

    market = _market_source(service, env.settings, max_quote_age_seconds)
    runtime = ExecutionRuntime(
        service,
        market,
        _clock,
        _sleep_until,
        env.settings.home,
        max_quote_age_seconds=max_quote_age_seconds,
        notify=env.notice,
    )
    data = await runtime.run(parent, dry_run=dry_run)
    return data, _touch_warning(service, parent, data)


def _exit_code(data: dict[str, Any]) -> int:
    """0 for a dry run and ``DONE``; the stop cause's own code for ``STOPPED`` (Spec 35 §10)."""
    if data.get("dry_run") or data.get("state") == "DONE":
        return 0
    if data.get("state") == "STOPPED":
        for error in reversed(data.get("errors") or []):
            value = error.get("exit_code")
            if isinstance(value, int) and not isinstance(value, bool):
                return value
    return 1


def _text(data: dict[str, Any]) -> str:
    window = data["window"]
    span = f"{window['start']} to {window['end']}"
    if window["interval"] is not None:
        span += f", every {window['interval']}s"
    head = render.record(
        [
            ("parent", data["parent_id"]),
            ("attempt", data["attempt"]),
            ("state", data["state"]),
            ("algo", f"{data['algo']} ({data['profile']})"),
            *exec_orders.head_rows(data),
            ("account", f"{data['connector']}:{data['account']}"),
            ("symbol", data["symbol"]),
            ("side", data["side"]),
            ("qty", data["qty"]),
            ("window", span),
            ("reference price", data["reference_price"]),
            ("filled", f"{data['filled_qty']} of {data['qty']} ({data['unfilled_qty']} left)"),
            ("halted", data["halted"]),
            ("mode", "dry run" if data["dry_run"] else "LIVE"),
            ("journal", data["journal"]["path"]),
        ]
    )
    slices = render.table(
        data["slices"],
        [
            ("index", "#", "r"),
            ("due_at", "Due", "l"),
            ("qty", "Qty", "r"),
            ("price_rule", "Price rule", "l"),
            ("price", "Price", "r"),
            ("reference_price", "Reference", "r"),
            ("plan_status", "Plan", "l"),
            ("order_status", "Order", "l"),
            ("filled_qty", "Filled", "r"),
            ("duplicate", "Dup", "l"),
            ("would_submit", "Would send", "l"),
        ],
    )
    totals = render.record(list(data["totals"].items()))
    errors = render.table(
        data["errors"],
        [("code", "Code", "l"), ("message", "Error", "l")],
    )
    blocks = [head, "Slices\n" + slices, "Totals\n" + totals, *exec_orders.blocks(data)]
    if data["errors"]:
        blocks.append("Errors\n" + errors)
    if data["dry_run"]:
        blocks.append("Dry run: nothing was sent. Add --live to send the plan.")
    return render.join(*blocks)


def add(app: typer.Typer) -> None:
    @cmd(
        exec_app,
        "run",
        "vt.exec.run.v1",
        group="exec",
        stream=True,
        help=(
            "Slice one parent order and send it through the connector service. --dry-run is "
            "the default; --live is the only switch that sends. " + _TOUCH_SOURCES
        ),
    )
    def exec_run(
        env: Env,
        account: Annotated[
            str,
            typer.Option("--account", help="The account, written <connector>:<account>."),
        ],
        symbol: Annotated[str, typer.Option("--symbol", help="The instrument symbol.")],
        side: Annotated[str, typer.Option("--side", help="buy or sell.")],
        qty: Annotated[str, typer.Option("--qty", help="The parent quantity, as a decimal.")],
        algo: Annotated[
            str | None,
            typer.Option(
                "--algo",
                help=(
                    "Needed unless an execution profile is in force: "
                    "market or limit, or an algorithm an installed package adds (entry point "
                    "group vector_trading.execution): twap, vwap and best-bid-ask are in the "
                    "plugins equitysi/twap, equitysi/vwap and equitysi/best-bid-ask."
                ),
            ),
        ] = None,
        window: Annotated[
            str | None,
            typer.Option(
                "--window",
                help=(
                    "START/END as ISO-8601 UTC instants; needed unless an execution profile is in "
                    "force."
                ),
            ),
        ] = None,
        interval: Annotated[
            str | None,
            typer.Option("--interval", help="Slice interval: 30m, 90s, 1h or seconds."),
        ] = None,
        limit_price: Annotated[
            str | None,
            typer.Option(
                "--limit-price",
                help=(
                    "The parent limit or limit cap, as a decimal. market takes one only on a venue "
                    "without MARKET orders, and runs there as limit."
                ),
            ),
        ] = None,
        max_quote_age_seconds: Annotated[
            int | None,
            typer.Option(
                "--max-quote-age-seconds",
                "--max-quote-age",
                help="A touch older than this many seconds is stale (default: 5).",
            ),
        ] = None,
        touch: Annotated[
            str | None,
            typer.Option(
                "--touch",
                help=(
                    "join (default) or take, for best-bid-ask of the plugin "
                    "equitysi/best-bid-ask; the same as --param touch=."
                ),
            ),
        ] = None,
        lookback_days: Annotated[
            int | None,
            typer.Option(
                "--lookback-days",
                help=(
                    "Prior sessions: 3 to 20; 1 and 2 only with --fallback twap (default: 5). For "
                    "vwap of the plugin equitysi/vwap; the same as --param lookback_days=."
                ),
            ),
        ] = None,
        fallback: Annotated[
            str | None,
            typer.Option(
                "--fallback",
                help=(
                    "twap for equal slices when there is no volume profile, for vwap of the "
                    "plugin equitysi/vwap; the same as --param fallback=."
                ),
            ),
        ] = None,
        param: Annotated[
            list[str] | None,
            typer.Option(
                "--param",
                metavar="KEY=VALUE",
                help=(
                    "An option the algorithm declares, such as an installed algorithm's own "
                    "(repeat). Checked against the algorithm before anything is planned."
                ),
            ),
        ] = None,
        parent_id: Annotated[
            str | None,
            typer.Option(
                "--parent-id",
                help=(
                    "The parent id: 1 to 32 lowercase letters, digits or hyphens; derived if "
                    "absent."
                ),
            ),
        ] = None,
        execution_profile: Annotated[
            str | None,
            typer.Option("--execution-profile", metavar="ID|none", help=_PROFILE_HELP),
        ] = None,
        dry_run: Annotated[
            bool,
            typer.Option("--dry-run/--live", help="Dry run (default); --live sends the orders."),
        ] = True,
    ) -> Result:
        """Plan and advance one parent order; the report is ``vt.exec.run.v1``."""
        from vector_trading.cli.commands.connectors import _run
        from vector_trading.connectors.models import Side
        from vector_trading.services.execution import ParentOrder, Window, get_algo

        try:
            side_value = Side(side.strip().upper())
        except ValueError:
            raise ConfigError(f"--side '{side}' must be buy or sell.") from None
        limit_value = None if limit_price is None else _decimal(limit_price, "--limit-price")
        flags = {
            "--algo": algo, "--window": window, "--interval": interval, "--param": param or None,
            "--touch": touch, "--lookback-days": lookback_days, "--fallback": fallback,
            "--max-quote-age-seconds": max_quote_age_seconds,
        }  # fmt: skip
        pick = exec_orders.in_force(env, account, execution_profile, flags)
        if pick is not None:
            order = (account, symbol, side_value, _decimal(qty, "--qty"), limit_value)
            _check_parent_id(parent_id)
            return exec_orders.run(env, pick, order, parent_id, dry_run=dry_run)
        algo, window = exec_orders.needed("--algo", algo), exec_orders.needed("--window", window)
        max_quote_age_seconds = 5 if max_quote_age_seconds is None else max_quote_age_seconds
        # ``get_algo`` refuses a typo with EXEC_PARAM and names every valid algorithm.
        resolved = get_algo(algo)
        algo_name = resolved.name
        if max_quote_age_seconds <= 0:
            raise ConfigError("--max-quote-age-seconds must be greater than zero.")
        start, end = _window(window)
        interval_value = None if interval is None else _interval(interval)
        qty_value = _decimal(qty, "--qty")
        options: dict[str, Any] = {}
        if touch is not None:
            options["touch"] = touch
        if lookback_days is not None:
            options["lookback_days"] = lookback_days
        if fallback is not None:
            options["fallback"] = fallback
        options.update(param_options(resolved, param, options))
        _check_parent_id(parent_id)
        try:
            window_value = Window(start=start, end=end, interval=interval_value)
            parent = ParentOrder(
                parent_id=parent_id
                or _derive_parent_id(
                    account=account,
                    symbol=symbol,
                    side=side_value.value,
                    qty=qty_value,
                    limit_price=limit_value,
                    start=start,
                    end=end,
                    interval=interval_value,
                    algo=algo_name,
                    options=options,
                ),
                account=account,
                symbol=symbol,
                side=side_value,
                qty=qty_value,
                limit_price=limit_value,
                window=window_value,
                algo=algo_name,
                options=options,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"invalid parent order: {exc}") from None

        # ``_run`` is the one service construction (the connectors CLI owns it); the clock is
        # passed so the service, the journal and the report read the same instant.
        data, touch_warning = _run(
            env,
            lambda service: _advance(
                env,
                service,
                parent,
                dry_run=dry_run,
                max_quote_age_seconds=max_quote_age_seconds,
            ),
            clock=_clock,
        )
        warnings = [touch_warning] if touch_warning else []
        return Result(
            "vt.exec.run.v1",
            data,
            _text(data),
            exit_code=_exit_code(data),
            warnings=warnings,
        )

    exec_profiles.add(exec_app)
    app.add_typer(exec_app, name="exec")
