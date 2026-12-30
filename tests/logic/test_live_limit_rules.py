"""The rules of a live session on a venue without MARKET orders (Spec 33 sections 10.1 and 14.9), one
test per rule; a failure starts with the rule.

``LIV-R21``: the price of a LIMIT order at the close, and its value within every cap. What the rule
expects is worked out here in whole numbers, never with the code under test.
"""

from __future__ import annotations

from collections.abc import Coroutine, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors.models import OrderRequest, OrderType, Side, TimeInForce
from vector_trading.services import live
from vector_trading.services.paper import SignalBar

KEY = "dnse-sandbox:main"
BAR = datetime(2026, 1, 5, 9, tzinfo=UTC)
PERCENT = Decimal("0.01")


def told(rule: str, case: object, expected: object, got: object) -> str:
    return f"{rule}: {case}, expected {expected}, got {got}"


def done(work: Coroutine[Any, Any, Any]) -> Any:
    """The answer of a coroutine that waits for nothing."""
    try:
        work.send(None)
    except StopIteration as end:
        return end.value
    raise AssertionError("it waited")


# -- LIV-R21: the price and the cap ------------------------------------------------------------------


class Priced(NamedTuple):
    """One intent of a bar. The amounts of money are whole hundredths."""

    side: str
    close: int
    tick: int
    lot: int
    qty: int
    cap: int


def limit_of(case: Priced) -> int:
    """The nearest whole tick at or above the close for a BUY, at or below it for a SELL."""
    ticks, rest = divmod(case.close, case.tick)
    return (ticks + (case.side == "BUY" and rest > 0)) * case.tick


def priced(rng: Drawn) -> Priced:
    """Most closes lie on a tick or one hundredth beside it, and most caps at the value or beside it."""
    tick, lot = rng.choice((1, 5, 100, 1000, 5000, 10000)), rng.choice((1, 10, 100))
    close = rng.randint(1, 1000) * tick + rng.choice((0, 0, 1, -1, rng.randint(0, tick)))
    qty = rng.randint(1, 50) * lot + rng.choice((0, 0, 0, 0, 0, 1))
    case = Priced(rng.choice(("BUY", "SELL")), max(1, close), tick, lot, qty, 1)
    near = qty * rng.choice((limit_of(case), limit_of(case), case.close))
    return case._replace(cap=max(1, near + rng.choice((0, 0, 1, -1, tick, -tick, 10**9))))


class Desk:
    """The connector service as one decision sees it: it keeps what it was asked and given."""

    demo_only = True

    def __init__(self, case: Priced) -> None:
        self.case = case
        self.asked: list[str] = []
        self.sent: list[OrderRequest] = []

    def get_account(self, key: str) -> dict[str, Any]:
        return {"environment": "SANDBOX"}

    async def account_snapshot(self, key: str) -> dict[str, Any]:
        return {"cash": "1000000000", "positions": []}

    async def instruments(self, key: str) -> list[dict[str, Any]]:
        raise AssertionError("LIV-R21: the whole list of instruments was asked for")

    async def instrument(self, key: str, symbol: str) -> dict[str, Any]:
        self.asked.append(symbol)
        lot = str(self.case.lot)
        return {"symbol": symbol, "tick_size": str(self.case.tick * PERCENT), "step_size": lot,
                "min_qty": lot, "max_qty": "0", "min_notional": "0"}  # fmt: skip

    async def submit(self, key: str, order: OrderRequest, **rest: Any) -> dict[str, Any]:
        self.sent.append(order)
        ack = {"status": "NEW", "venue_order_id": "1001", "warnings": [], "duplicate": False}
        return {"risk": {"checks": []}, "ack": ack}


def decide(patch: pytest.MonkeyPatch, case: Priced, **style: Any) -> tuple[Desk, dict[str, Any]]:
    """The real ``run_live`` on one bar with one intent."""
    delta = float(case.qty if case.side == "BUY" else -case.qty)
    intent = {"symbol": "HPG", "delta_qty": delta, "reason": "REBALANCE"}
    closes = {"HPG": case.close / 100, "FPT": 99.0}
    signal = SignalBar(BAR, "steady", "vn", [], [intent], [], closes, "60m", BAR)
    desk = Desk(case)
    patch.setattr(live, "signal_bar", lambda *args, **kwargs: signal)
    report = done(
        live.run_live(
            SimpleNamespace(),  # type: ignore[arg-type]
            service=desk,  # type: ignore[arg-type]
            target=KEY,
            alpha="steady",
            dataset="feed",
            max_order_value=case.cap / 100,
            dry_run=False,
            clock=lambda: BAR + timedelta(minutes=2),
            **style,
        )
    )
    return desk, report


@pytest.fixture(scope="module", autouse=True)
def no_version() -> Iterator[None]:
    """The account runs an alpha: no strategy database is opened."""

    async def plan(*args: Any, **kwargs: Any) -> Any:
        return live._Plan()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(live, "_plan", plan)
        yield


AT_THE_CAP = Priced("BUY", 25_040_00, 100_00, 100, 100, 2_510_000_00)


@every(
    drawn(priced, size=24),
    AT_THE_CAP,
    AT_THE_CAP._replace(cap=2_509_999_00),
    AT_THE_CAP._replace(side="SELL"),
    AT_THE_CAP._replace(qty=101),
)
def test_liv_r21_the_price_and_the_cap(case: Priced) -> None:
    """LIV-R21: LIMIT at the close of the bar, a BUY rounded up to the tick and a SELL down, and only
    when its value at that price is within the cap. Close 25,040, tick 100, 100 shares: BUY at 25,100
    with the cap 2,510,000, and nothing with 2,509,999."""
    limit = limit_of(case)
    goes = limit > 0 and case.qty % case.lot == 0 and case.qty * limit <= case.cap
    with pytest.MonkeyPatch.context() as patch:
        desk, report = decide(patch, case, order_style="limit_at_close")
    sent = [(order.side, order.type, order.tif, order.qty, order.limit_price)
            for order in desk.sent]  # fmt: skip
    wanted = (Side(case.side), OrderType.LIMIT, TimeInForce.DAY, Decimal(case.qty), limit * PERCENT)
    assert sent == [wanted] * goes, told("LIV-R21", case, [wanted] * goes, sent)
    counts = (len(report["orders"]), len(report["rejected"]), report["errors"], desk.asked)
    expected = (int(goes), int(not goes), [], ["HPG"])
    assert counts == expected, told("LIV-R21", case, expected, counts)
