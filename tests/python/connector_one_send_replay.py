"""Replay one recorded day of submits and repeats through the real ``ConnectorService`` (CAP-02).

    python tests/python/connector_one_send_replay.py < tests/golden/connector_one_send/day.events.jsonl

Each JSON line is one submit: ``id``, ``at`` (the service clock) and ``order``. The service runs
on a ``MemoryStore``, a temporary home and the in-memory fake; nothing leaves the process. The end
state is printed as one JSON object with sorted keys, decimals and counts as strings: per event
its outcome (``accepted`` for a new order or a repeat of it, with the venue order id, or the
refusal's code), the day's ids and notional as the caps count them, the send journal's ids, and
the venue's orders, writes and filled quantity per side. A redelivered event must give the same
record as its first delivery; any that does not is listed under ``mismatches``.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService

CREDS = {"api_key": "replay-key-1234", "api_secret": "replay-secret-1234"}
ACCOUNT = "fake:main"
LIMITS = {
    "max_order_value": "1000",
    "max_orders_per_day": 3,
    "max_notional_per_day": "2000",
    "caps_currency": "USDT",
}
OPENED_AT = "2026-11-24T08:59:00Z"


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class Clock:
    def __init__(self) -> None:
        self.now = _time(OPENED_AT)

    def __call__(self) -> datetime:
        return self.now


class ForgetfulVenue(FakeConnector):
    """The fake in memory that, like DNSE, cannot find an id again: every submit books anew."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)

    async def submit(self, order: OrderRequest) -> OrderAck:
        self._content.pop(order.client_order_id, None)
        return await super().submit(order)


async def _apply(svc: ConnectorService, clock: Clock, event: Mapping[str, Any]) -> dict[str, Any]:
    clock.now = _time(str(event["at"]))
    try:
        result = await svc.submit(ACCOUNT, event["order"], dry_run=False)
    except ConnectorError as error:
        return {"outcome": error.code, "venue_order_id": None}
    return {"outcome": "accepted", "venue_order_id": result["ack"]["venue_order_id"]}


async def replay(lines: list[str]) -> dict[str, Any]:
    clock = Clock()
    events: dict[str, dict[str, Any]] = {}
    mismatches: list[str] = []
    with tempfile.TemporaryDirectory() as home:
        async with ConnectorService(
            Path(home),
            store=MemoryStore(),
            clock=clock,
            monotonic=lambda: 0.0,
            connectors={"fake": ForgetfulVenue},
            order_proof=lambda connector_id, cls: None,
        ) as svc:
            svc.add_account(ACCOUNT, environment="sandbox", fields=CREDS, **LIMITS)
            await svc.auth(ACCOUNT)
            for line in lines:
                event = json.loads(line)
                record = await _apply(svc, clock, event)
                event_id = str(event["id"])
                if events.setdefault(event_id, record) != record:
                    mismatches.append(event_id)
            ids, notional = svc._sent_today(ACCOUNT, clock.now)
            connector: Any = svc._open[ACCOUNT]
            filled: dict[str, Decimal] = {"BUY": Decimal("0"), "SELL": Decimal("0")}
            for fill in connector._fills:
                filled[fill.side.value] += fill.qty
            state = {
                "events": events,
                "mismatches": sorted(set(mismatches)),
                "day": {"ids": sorted(ids), "orders": str(len(ids)), "notional": str(notional)},
                "journal": sorted(svc.send_journal(ACCOUNT).read()),
                "venue": {
                    "orders": [
                        {
                            "client_order_id": order.client_order_id,
                            "side": order.side.value,
                            "qty": str(order.qty),
                            "status": order.status.value,
                        }
                        for order in connector._orders.values()
                    ],
                    "writes": str(connector.transport.writes),
                    "filled_qty": {side: str(qty) for side, qty in filled.items()},
                },
            }
    return state


def main() -> int:
    lines = [line for line in sys.stdin.read().splitlines() if line.strip()]
    state = asyncio.run(replay(lines))
    sys.stdout.write(json.dumps(state, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
