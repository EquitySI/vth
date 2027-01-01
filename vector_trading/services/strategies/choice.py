"""What a person chooses when an account gets a version (Spec 40 section 10.6): Paper or Live, and
the symbol where the version leaves it open.

A slot on ``paper`` decides on every bar and sends no order. A row without a mode is from before
the choice, or from a command without ``--mode``: it runs ``live``, as it always did. A row without
symbols runs on every symbol of its version.
"""

from __future__ import annotations

import ast
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

from vector_trading.connectors.errors import ConnectorError
from vector_trading.errors import ConfigError, DataError
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionProfileAlgo,
    ExecutionProfileBar,
    ExecutionProfileInvalid,
    ExecutionProfileMissing,
)
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db
from vector_trading.services.strategies.errors import invalid

PAPER: Final = "paper"
LIVE: Final = "live"
MODES: Final = (PAPER, LIVE)

#: What a venue answers when nobody knows yet whether it takes the symbol: ask again.
_ASK_AGAIN: Final = frozenset({"VENUE_UNAVAILABLE", "CONNECTOR_RATE_LIMITED"})


@dataclass(frozen=True)
class Choice:
    """The mode and the symbols of one assignment, as they are stored (``None``: not chosen)."""

    run_mode: str | None = None
    symbols: tuple[str, ...] | None = None

    @classmethod
    def of(cls, row: Mapping[str, Any] | None) -> Choice:
        """The choice of an assignment; a row without the two fields has none."""
        if row is None:
            return cls()
        symbols = row.get("symbols")
        return cls(row.get("run_mode"), None if symbols is None else tuple(symbols))

    @property
    def paper(self) -> bool:
        """Whether the slot sends nothing. A mode that this code does not know sends nothing."""
        return self.run_mode not in (None, LIVE)

    @property
    def mode(self) -> str:
        return PAPER if self.paper else LIVE

    def same(self, other: Choice) -> bool:
        """Whether both run alike: a row without a mode runs live."""
        return (self.mode, self.symbols) == (other.mode, other.symbols)

    def document(self) -> dict[str, Any]:
        """``run_mode`` and ``symbols`` as ``strategies assign`` and ``history`` show them."""
        symbols = None if self.symbols is None else list(self.symbols)
        return {"run_mode": self.run_mode, "symbols": symbols}

    def words(self) -> str:
        """The choice in a message: ``" on paper with BTCUSDT"``; nothing without one."""
        mode = {None: "", LIVE: " live"}.get(self.run_mode, " on paper")
        return mode + ("" if self.symbols is None else f" with {', '.join(self.symbols)}")


def asked(run_mode: str | None, symbols: Iterable[str] | None) -> Choice:
    """The choice of a command: each symbol once, in the order of the alphabet."""
    if run_mode is not None and run_mode not in MODES:
        raise invalid([("--mode", f"'{run_mode}' is not {' or '.join(MODES)}.")])
    names = tuple(sorted({str(symbol) for symbol in symbols or ()}))
    return Choice(run_mode, names or None)


def only(net: Mapping[str, float], symbols: Iterable[str] | None) -> dict[str, float]:
    """The targets with the chosen symbols: every other one is 0, and no chosen one is made
    larger (LIV-R29)."""
    if symbols is None:
        return dict(net)
    chosen = set(symbols)
    return {symbol: weight if symbol in chosen else 0.0 for symbol, weight in net.items()}


def covers(row: Choice, symbols: Iterable[str] | None) -> bool:
    """Whether a row ran all of ``symbols``, and sent its orders (LIV-R31). ``symbols`` is ``None``
    for every symbol of the version, which a row with chosen ones did not run."""
    if row.paper:
        return False
    if row.symbols is None:
        return True
    return symbols is not None and set(symbols) <= set(row.symbols)


# -- the symbol ------------------------------------------------------------------------------------


def dataset_symbols(settings: Settings, pins: Mapping[str, Any]) -> list[str]:
    """The symbols of the dataset that a version pins, as this machine holds it (``[]`` when the
    dataset is not here)."""
    from vector_trading.services import data as data_service

    dataset = str((pins.get("data") or {}).get("dataset") or "")
    if not dataset:
        return []
    try:
        found = data_service.dataset_info(settings, dataset).get("symbols") or []
    except (ConfigError, DataError, OSError):
        return []
    return [str(symbol) for symbol in found]


def leaves_open(conn: sqlite3.Connection, pins: Mapping[str, Any], symbols: list[str]) -> bool:
    """Whether a version leaves the symbol to the person: one member whose pinned source names no
    ``targets`` and no ``legs``, on a dataset of two symbols or more. The source is only read."""
    from vector_trading.host import spec
    from vector_trading.services import alphas

    members = pins.get("members") or []
    if len(members) != 1 or len(symbols) < 2:
        return False
    held = db.source(conn, str(members[0]["source_hash"]))
    if held is None:
        return False
    try:
        found = alphas.register_alpha_defs(ast.parse(held["source"]), str(members[0]["alpha"]))
        declared = [spec.declared_in(fn, call) for fn, call in found]
    except (SyntaxError, ValueError, ConfigError):
        return False
    return len(declared) == 1 and not declared[0]["targets"] and not declared[0]["legs"]


def futures(pins: Mapping[str, Any]) -> bool:
    """Whether the profile that a version pins is one of futures."""
    return ((pins.get("profile") or {}).get("content") or {}).get("kind") == "future"


class Venue(Protocol):
    """The one read a chosen symbol needs."""

    async def instrument(self, target: str, symbol: str) -> dict[str, Any]: ...


async def require_symbols(
    settings: Settings,
    conn: sqlite3.Connection,
    service: Venue,
    key: str,
    ref: str,
    pins: Mapping[str, Any],
    choice: Choice,
) -> None:
    """Refuse chosen symbols that the version does not leave open, that its dataset does not hold or
    that the account cannot trade. Nothing is stored."""
    if choice.symbols is None:
        return
    held = dataset_symbols(settings, pins)
    if not leaves_open(conn, pins, held):
        raise invalid(
            [
                (
                    "--symbol",
                    f"{ref} has its symbols fixed. Leave --symbol out: it runs on all of them.",
                )
            ]
        )
    for symbol in choice.symbols:
        if symbol not in held:
            dataset = pins["data"]["dataset"]
            raise invalid([("--symbol", f"'{symbol}' is not in the dataset '{dataset}' of {ref}.")])
        try:
            await service.instrument(key, symbol)
        except ConnectorError as exc:
            if exc.code in _ASK_AGAIN:
                raise
            raise invalid([("--symbol", f"{key} cannot trade '{symbol}': {exc}")]) from exc


# -- the execution profile -------------------------------------------------------------------------

_PROBLEMS: Final = {
    error.code: error
    for error in (
        ExecutionProfileAlgo,
        ExecutionProfileBar,
        ExecutionProfileInvalid,
        ExecutionProfileMissing,
    )
}


def profile_block(
    settings: Settings,
    key: str,
    to: Mapping[str, Any],
    pins: Mapping[str, Any],
    now: datetime,
) -> dict[str, Any] | None:
    """``execution_profile`` of a preview (Spec 40 section 10.7): the profile that would count for
    the orders of the assignment ``to``, that of the strategy, else that of the account, and what
    is wrong with it. ``None`` when none counts. ``pins`` are those of its version."""
    pick = profile_choice.for_bars(settings, key, to)
    if pick is None:
        return None
    block: dict[str, Any] = {"id": pick.id, "version": pick.version, "hash": pick.sha256}
    block |= {"from": pick.origin, "problem": None, "bar": None}
    try:
        chosen = profile_choice.take(settings, pick)
        block |= {"version": chosen.version, "hash": chosen.sha256}
        profile_choice.algo_of(chosen)
        market, interval = pins["profile"]["content"], str(pins["data"]["interval"])
        if (unfit := profile_choice.bar_problem(chosen, market, interval, now)) is not None:
            raise unfit
    except ExecutionError as error:
        if isinstance(error, ExecutionProfileMissing):
            block["hash"] = None
        command = _command(error, block)
        block["problem"] = {"code": error.code, "message": str(error), "command": command}
        block["bar"] = error.details.get("bar")
    return block


def _command(error: ExecutionError, block: Mapping[str, Any]) -> str | None:
    """The command that helps with the problem of a profile, or ``None``."""
    version = block["version"]
    if isinstance(error, ExecutionProfileMissing):
        if plugin := error.details.get("plugin"):
            at = f" --version {version}" if version else ""
            return f"vth plugins install {plugin}{at}"
        return "vth exec profiles save FILE" if block["id"].startswith("local/") else None
    if isinstance(error, ExecutionProfileInvalid):
        return f"vth exec profiles show {block['id']}" + (f"@{version}" if version else "")
    return None


def refusal(block: Mapping[str, Any]) -> ExecutionError:
    """The refusal of a confirm whose profile cannot be used: the code of the problem, and the
    block as its details."""
    problem = block["problem"]
    return _PROBLEMS[problem["code"]](problem["message"], details=dict(block))


# -- the mode --------------------------------------------------------------------------------------


def require_demo(service: Any, key: str) -> None:
    """Refuse an account that is not proved to be a demo one, with ``LIVE_SESSION_DEMO_ONLY``."""
    from vector_trading.connectors.service import AccountRef
    from vector_trading.services.live_session_base import require_demo_account

    ref = AccountRef.parse(key)
    require_demo_account(service.store.load(ref.connector, ref.account))


def modes(service: Any, key: str) -> list[dict[str, Any]]:
    """What the account allows (``vt.live.slot.v1``). The gates of a version are with its choice."""
    reason: str | None = None
    try:
        require_demo(service, key)
    except ConnectorError as exc:
        reason = str(exc)
    return [
        {"mode": PAPER, "available": True, "reason": None},
        {"mode": LIVE, "available": reason is None, "reason": reason},
    ]
