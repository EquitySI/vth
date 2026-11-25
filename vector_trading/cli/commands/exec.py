"""``exec``: one parent order sliced by an executor and sent through the connector service.

Spec 35 section 13. This module parses the flags, derives the parent id, builds the runtime and
renders its ``vt.exec.run.v1`` report. It owns no guard, no clock policy and no algorithm: the
service keeps the live guard and the audit, the runtime keeps the plan and the journal, and
``--dry-run`` is the default. ``--live`` is the only switch that sends, and it reaches
``ConnectorService.submit`` unchanged.

The command does not use ``from __future__ import annotations``: Typer reads the real annotation
objects, and this module is imported by ``pbt --help``.
"""

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

exec_app = typer.Typer(
    help="Execution: slice a parent order and send it through the connector service.",
    no_args_is_help=True,
)

#: The binding sentence Spec 35 section 13 requires in the help and on every best-bid-ask run.
_FAKE_ONLY = (
    "The algorithm 'best-bid-ask' is proven on the fake connector only until EXE-05; "
    "do not run it against a real venue."
)

_PARENT_ID = re.compile(r"^[a-z0-9-]{1,32}$")
_INTERVAL = re.compile(r"^([0-9]+)([smhd]?)$", re.IGNORECASE)
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


class _StepClock:
    """Wall-clock UTC, frozen while one market snapshot is built (Spec 35 section 5).

    The runtime reads the clock at the start of a step and hands that reading to the source;
    ``CoreSource`` then asks the service for a quote, and the connector reads the same clock
    again. Without the freeze the quote is a few milliseconds after the reading and
    ``Snapshot`` refuses it as a future reading. Pinning the one reading for the duration of
    the snapshot keeps a quote at exactly ``snapshot.at``: no future quote is admitted, and the
    steps, the journal and the report share the reading.
    """

    def __init__(self) -> None:
        self._pinned: datetime | None = None

    def __call__(self) -> datetime:
        return self._pinned if self._pinned is not None else datetime.now(UTC)

    @contextmanager
    def pinned(self, at: datetime) -> Iterator[None]:
        """Freeze every reading at ``at`` for the block; nested pins restore the previous one."""
        previous = self._pinned
        self._pinned = at
        try:
            yield
        finally:
            self._pinned = previous


_clock = _StepClock()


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


class _PinnedSource:
    """Build one snapshot under the step's clock reading (see :class:`_StepClock`)."""

    def __init__(self, source: Any, clock: Any) -> None:
        self._source = source
        self._clock = clock

    async def constraints(self, target: str, symbol: str) -> Any:
        return await self._source.constraints(target, symbol)

    async def history(self, target: str, symbol: str, *, before: datetime) -> Any:
        return await self._source.history(target, symbol, before=before)

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Any:
        pin = getattr(self._clock, "pinned", None)
        if pin is None:  # a test clock is already fixed; nothing to pin
            return await self._source.snapshot(target, symbol, at)
        with pin(at):
            return await self._source.snapshot(target, symbol, at)


class _ReferencePriceFallback:
    """Apply ``--reference-price`` only where the market source has no price.

    The source owns the reference price (Spec 35 section 9); an explicit value is a fallback for
    an account with no usable touch and no closed bar before the reading, and a computed value
    always wins. The wrapper changes no other source method.
    """

    def __init__(self, source: Any, value: Decimal) -> None:
        self._source = source
        self._value = value

    async def constraints(self, target: str, symbol: str) -> Any:
        return await self._source.constraints(target, symbol)

    async def history(self, target: str, symbol: str, *, before: datetime) -> Any:
        return await self._source.history(target, symbol, before=before)

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Any:
        snapshot = await self._source.snapshot(target, symbol, at)
        if snapshot.reference_price is not None:
            return snapshot
        return replace(snapshot, reference_price=self._value)


async def _advance(
    env: Env,
    service: Any,
    parent: Any,
    *,
    dry_run: bool,
    max_quote_age_seconds: int,
    reference_price: Decimal | None,
) -> dict[str, Any]:
    """Build the runtime over this service and advance one parent."""
    from vector_trading.services.execution import CoreSource, ExecutionRuntime

    clock = _clock
    market: Any = CoreSource(service, env.settings, max_quote_age_seconds=max_quote_age_seconds)
    market = _PinnedSource(market, clock)
    if reference_price is not None:
        market = _ReferencePriceFallback(market, reference_price)
    runtime = ExecutionRuntime(
        service,
        market,
        clock,
        _sleep_until,
        env.settings.home,
        max_quote_age_seconds=max_quote_age_seconds,
    )
    return await runtime.run(parent, dry_run=dry_run)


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
    blocks = [head, "Slices\n" + slices, "Totals\n" + totals]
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
        help=(
            "Slice one parent order and send it through the connector service. --dry-run is "
            "the default; --live is the only switch that sends. " + _FAKE_ONLY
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
            str,
            typer.Option(
                "--algo",
                help="market, limit, best-bid-ask, twap or vwap.",
            ),
        ],
        window: Annotated[
            str,
            typer.Option("--window", help="START/END as ISO-8601 UTC instants."),
        ],
        interval: Annotated[
            str | None,
            typer.Option("--interval", help="Slice interval: 30m, 90s, 1h or seconds."),
        ] = None,
        limit_price: Annotated[
            str | None,
            typer.Option("--limit-price", help="The parent limit or limit cap, as a decimal."),
        ] = None,
        reference_price: Annotated[
            str | None,
            typer.Option(
                "--reference-price",
                help=(
                    "A fallback reference price, used only when the venue has no usable touch "
                    "and the store has no closed bar before the reading."
                ),
            ),
        ] = None,
        max_quote_age_seconds: Annotated[
            int,
            typer.Option(
                "--max-quote-age-seconds",
                "--max-quote-age",
                help="A touch older than this many seconds is stale (default: 5).",
            ),
        ] = 5,
        touch: Annotated[
            str | None,
            typer.Option("--touch", help="best-bid-ask only: join (default) or take."),
        ] = None,
        lookback_days: Annotated[
            int | None,
            typer.Option("--lookback-days", help="vwap only: prior sessions (1 to 20, default 5)."),
        ] = None,
        fallback: Annotated[
            str | None,
            typer.Option("--fallback", help="vwap only: twap for an explicit uniform profile."),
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
        # ``get_algo`` refuses a typo with EXEC_PARAM and names every valid algorithm.
        algo_name = get_algo(algo).name
        if max_quote_age_seconds <= 0:
            raise ConfigError("--max-quote-age-seconds must be greater than zero.")
        start, end = _window(window)
        interval_value = None if interval is None else _interval(interval)
        limit_value = None if limit_price is None else _decimal(limit_price, "--limit-price")
        reference_value = (
            None if reference_price is None else _decimal(reference_price, "--reference-price")
        )
        if reference_value is not None and reference_value <= 0:
            raise ConfigError("--reference-price must be greater than zero.")
        qty_value = _decimal(qty, "--qty")
        options: dict[str, Any] = {}
        if touch is not None:
            options["touch"] = touch
        if lookback_days is not None:
            options["lookback_days"] = lookback_days
        if fallback is not None:
            options["fallback"] = fallback
        chosen = parent_id if parent_id is not None else None
        if chosen is not None and not _PARENT_ID.fullmatch(chosen):
            raise ConfigError(f"--parent-id '{parent_id}' must match [a-z0-9-]{{1,32}}.")
        try:
            window_value = Window(start=start, end=end, interval=interval_value)
            parent = ParentOrder(
                parent_id=chosen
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
        data = _run(
            env,
            lambda service: _advance(
                env,
                service,
                parent,
                dry_run=dry_run,
                max_quote_age_seconds=max_quote_age_seconds,
                reference_price=reference_value,
            ),
            clock=_clock,
        )
        warnings = [_FAKE_ONLY] if algo_name == "best-bid-ask" else []
        return Result(
            "vt.exec.run.v1",
            data,
            _text(data),
            exit_code=_exit_code(data),
            warnings=warnings,
        )

    app.add_typer(exec_app, name="exec")
