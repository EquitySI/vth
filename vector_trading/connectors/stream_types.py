"""What the event stream of an account declares: the words of a venue and what a caller gets.

:mod:`vector_trading.connectors.stream` holds the connection and runs them (Spec 33 section 14.12).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from vector_trading.connectors.models import Quote, StreamAnswer, TradingRules

__all__ = ["OnChange", "StreamsEvents", "WatchState", "WatchUpdate", "watch_event"]


# ------------------------------------------------------------------------- what a connector says


@runtime_checkable
class StreamsEvents(Protocol):
    """The words of a venue's stream; asked only when ``Capabilities.supports_stream`` is true.

    They do no I/O. ``contract_revision`` stays 2: a connector without them works as before."""

    def stream_url(self) -> str:
        """The ``wss`` address, on a host of ``Connector.stream_hosts``."""

    def stream_hello(self, now: datetime) -> list[str]:
        """The first messages of one connection: the sign-in, made anew for each connection, with
        a nonce that is used once."""

    def stream_subscribe(self, symbols: Sequence[str]) -> list[str]:
        """The messages that ask for the events, sent once the sign-in was accepted."""

    def stream_read(self, message: str | bytes) -> StreamAnswer:
        """What a message means. An exception says that it cannot be read."""


# --------------------------------------------------------------------------- what the caller gets


class WatchState(StrEnum):
    """Where the stream of an account stands."""

    CONNECTING = "connecting"
    LIVE = "live"
    #: The connection was lost; the next one opens after ``WatchUpdate.retry_in`` seconds.
    WAITING = "waiting"
    #: The sign-in was refused or has ended: nothing is tried until the person signs in.
    SIGNED_OUT = "signed_out"


@dataclass(frozen=True)
class WatchUpdate:
    """One change handed to the caller; only the fields that changed are set.

    ``orders`` and ``fills`` are the documents of ``open_orders`` and ``fills`` (the fills since
    the last update), ``account`` that of ``account_snapshot``. ``skipped`` counts the messages of
    this watch that could not be read.
    """

    state: WatchState
    retry_in: float | None = None
    orders: list[dict[str, Any]] | None = None
    fills: list[dict[str, Any]] | None = None
    account: dict[str, Any] | None = None
    quote: Quote | None = None
    rules: TradingRules | None = None
    skipped: int = 0


OnChange = Callable[[WatchUpdate], "Awaitable[None] | None"]


def watch_event(update: WatchUpdate) -> tuple[str, dict[str, Any]] | None:
    """The event of ``vth connectors watch`` for an update: its name and its fields.

    ``state`` for a new state and ``changed`` for the parts that were read; ``None`` for anything
    else. An event names a part and holds no figure, symbol, order id or account number: the client
    reads the account again.
    """
    if update.quote is not None or update.rules is not None:
        return None
    if update.orders is None and update.fills is None and update.account is None:
        retry = {} if update.retry_in is None else {"retry_in": update.retry_in}
        return "state", {"state": update.state.value, **retry}
    # Fills without the orders are a read that failed half-way: it is made again.
    read = {"orders": update.orders, "account": update.account}
    parts = [part for part, document in read.items() if document is not None]
    return ("changed", {"parts": parts}) if parts else None
