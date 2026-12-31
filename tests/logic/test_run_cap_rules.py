"""The cap of a run at the order's own price (Spec 43 section 3.12): ``CAP-R5`` and ``CAP-R6``.

The real ``run_live`` hands the orders of one bar to the real connector service, over the core's fake
venue in memory. The rules are judged by the orders that reach the venue, never by the report alone.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, ClassVar, NamedTuple

import pytest

from logic.caps_cases import DAY, RUN, SYMBOL, TARGET, Desk, Venue
from vector_trading.connectors.models import Instrument, OrderAck, OrderRequest, Quote
from vector_trading.services import live
from vector_trading.services.paper import SignalBar

ETH = "ETHUSDT"
ONE = Decimal(1)
CENT = Decimal("0.01")


class Intent(NamedTuple):
    """One order that a bar asks for, and the prices the venue shows for it, read after read: the
    last one stays."""

    side: str
    qty: str
    close: str
    bids: tuple[str, ...]
    symbol: str = SYMBOL


class RunVenue(Venue):
    """The fake venue with a price for each symbol. It keeps every order it is handed."""

    bids: ClassVar[dict[str, list[Decimal]]] = {}
    handed: ClassVar[list[OrderRequest]] = []

    async def instruments(self) -> list[Instrument]:
        return [self._instrument(symbol) for symbol in (SYMBOL, ETH)]

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        left = type(self).bids[symbol]
        bid = left.pop(0) if len(left) > 1 else left[0]
        return Quote(symbol, bid, bid + CENT, ONE, ONE, self.now())

    async def submit(self, order: OrderRequest) -> OrderAck:
        type(self).handed.append(order)
        return await super().submit(order)


class RunDesk(Desk):
    """An account of a real service, and runs of one bar on it."""

    def __init__(self, venue: type[RunVenue] = RunVenue) -> None:
        super().__init__(venue)
        self.venue.unit = Decimal("0.00001"), CENT

    @property
    def handed(self) -> list[OrderRequest]:
        """The orders that reached the venue in the last run."""
        return list(self.venue.handed)  # type: ignore[attr-defined]

    def run(
        self, *intents: Intent, cap: str, dry_run: bool = False, style: str = "market"
    ) -> dict[str, Any]:
        """The report of ``run_live`` on a bar that asks for ``intents``."""
        self.number += 1
        bar = DAY + timedelta(hours=self.number)
        self.now = bar + timedelta(minutes=2)
        self.venue.handed = []  # type: ignore[attr-defined]
        self.venue.bids = {  # type: ignore[attr-defined]
            intent.symbol: [Decimal(bid) for bid in intent.bids] for intent in intents
        }
        asked: list[Mapping[str, Any]] = [
            {
                "symbol": intent.symbol,
                "delta_qty": float(intent.qty) * (1 if intent.side == "BUY" else -1),
                "reason": "REBALANCE",
            }
            for intent in intents
        ]
        closes = {intent.symbol: float(intent.close) for intent in intents}
        signal = SignalBar(bar, "steady", "spot", [], asked, [], closes, "60m", bar)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(live, "signal_bar", lambda *args, **kwargs: signal)
            return RUN(
                live.run_live(
                    SimpleNamespace(),  # type: ignore[arg-type]
                    service=self.service,
                    target=TARGET,
                    alpha="steady",
                    dataset="feed",
                    max_order_value=float(cap),
                    dry_run=dry_run,
                    clock=lambda: self.now,
                    order_style=style,  # type: ignore[arg-type]
                )
            )


@pytest.fixture(scope="module", autouse=True)
def no_version() -> Iterator[None]:
    """The account runs an alpha: no strategy database is opened."""

    async def plan(*args: Any, **kwargs: Any) -> Any:
        return live._Plan()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(live, "_plan", plan)
        yield


@pytest.fixture
def desk() -> Iterator[RunDesk]:
    made = RunDesk()
    yield made
    made.close()


def test_cap_r5_no_order_above_the_cap_of_the_run_reaches_the_venue(desk: RunDesk) -> None:
    """CAP-R5: run cap 10, account cap 100, SELL MARKET 0.001 with a close of 10,000.00. With the bid at
    9,990.00 it is worth 10.00 and goes out. With the bid at 10,010.00 it is worth 10.01."""
    desk.caps(max_order_value=Decimal(100))
    sale = Intent("SELL", "0.001", "10000.00", ("9990.00",))
    desk.run(sale, cap="10")
    assert [order.qty for order in desk.handed] == [Decimal("0.001")], "CAP-R5: bid 9,990.00"
    desk.run(sale._replace(bids=("10010.00",)), cap="10")
    worth = [order.qty * Decimal("10010.00") for order in desk.handed]
    assert all(value <= 10 for value in worth), f"CAP-R5: bid 10,010.00, cap 10, sent worth {worth}"
