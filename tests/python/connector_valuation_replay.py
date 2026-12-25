"""Replay one recorded day of submits through the real ``ConnectorService`` (CAP-01a, CAP-01b).

    python tests/python/connector_valuation_replay.py < tests/golden/connector_valuation/day.events.jsonl

Each JSON line is one submit: ``id``, ``at`` (the service clock), ``account``, ``order``, an
optional ``reference_price`` and ``dry_run``, and the venue's ``touch`` at that moment (``null``
when the venue has none). The service runs on a ``MemoryStore``, a temporary home and the in-memory
fake; nothing leaves the process. The end state is printed as one JSON object with sorted keys and
decimals and counts as strings: per event its outcome and valuation, the day's sent count and notional as the
caps count them, the venue's orders and the filled notional. A redelivered event must give the same
record as its first delivery; any that does not is listed under ``mismatches``.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import ConnectorError, ConstraintViolation
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Capabilities, Instrument, Quote
from vector_trading.connectors.service import ConnectorService

CREDS = {"api_key": "replay-key-1234", "api_secret": "replay-secret-1234"}
#: The accounts of the recorded day and their caps; ``fake:legacy`` names no caps currency.
ACCOUNTS: Mapping[str, Mapping[str, str]] = {
    "fake:main": {
        "max_order_value": "1000",
        "max_notional_per_day": "1000",
        "caps_currency": "USDT",
    },
    "fake-shared:main": {"max_order_value": "1000", "caps_currency": "USDT"},
    "fake:legacy": {"max_order_value": "1000"},
}
#: A symbol quoted in BTC, so its value is not an amount in the caps currency USDT.
ETHBTC = Instrument(
    symbol="ETHBTC",
    base="ETH",
    quote="BTC",
    kind="spot",
    market="spot",
    tick_size=Decimal("0.00001"),
    step_size=Decimal("0.001"),
    min_qty=Decimal("0.001"),
    max_qty=Decimal("10000"),
    min_notional=Decimal("0.0001"),
)
OPENED_AT = "2026-11-24T08:59:00Z"


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class Clock:
    def __init__(self) -> None:
        self.now = _time(OPENED_AT)

    def __call__(self) -> datetime:
        return self.now


class ReplayVenue(FakeConnector):
    """The fake in memory, answering the touch recorded on the current event."""

    touch: ClassVar[Mapping[str, Any] | None] = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)

    def _instrument(self, symbol: str) -> Instrument:
        return ETHBTC if symbol == "ETHBTC" else super()._instrument(symbol)

    async def instruments(self) -> list[Instrument]:
        return [*await super().instruments(), ETHBTC]

    async def quote(self, symbol: str, *, at: datetime | None = None) -> Quote | None:
        await super().quote(symbol, at=at)
        recorded = ReplayVenue.touch
        if recorded is None:
            return None
        return Quote(
            symbol=str(recorded.get("symbol", symbol)),
            bid=Decimal(str(recorded["bid"])),
            ask=Decimal(str(recorded["ask"])),
            bid_size=Decimal("1"),
            ask_size=Decimal("1"),
            at=_time(str(recorded["at"])),
        )


class NoTouchVenue(ReplayVenue):
    """A venue that declares no touch, like a connector without ``supports_quote``."""

    id = "fake-shared"
    capabilities: ClassVar[Capabilities] = replace(FakeConnector.capabilities, supports_quote=False)


def _field(error: ConnectorError) -> str | None:
    if isinstance(error, ConstraintViolation) and error.problems:
        return error.problems[0]["field"]
    field = error.details.get("field")
    return None if field is None else str(field)


async def _apply(svc: ConnectorService, clock: Clock, event: Mapping[str, Any]) -> dict[str, Any]:
    clock.now = _time(str(event["at"]))
    ReplayVenue.touch = event.get("touch")
    account = str(event["account"])
    dry_run = bool(event.get("dry_run", False))
    record: dict[str, Any] = {"code": None, "field": None, "reason": None}
    try:
        result = await svc.submit(
            account,
            event["order"],
            dry_run=dry_run,
            reference_price=event.get("reference_price"),
        )
    except ConnectorError as error:
        record.update(outcome="refused", code=error.code, field=_field(error))
        record["reason"] = error.details.get("reason")
        risk = svc.audit(account).read()[-1]["risk"]
    else:
        if dry_run:
            record["outcome"] = "would_submit" if result["would_submit"] else "would_refuse"
        else:
            record["outcome"] = "sent"
        risk = result["risk"]
    record["failed_checks"] = sorted(item["name"] for item in risk["checks"] if not item["ok"])
    for key in ("order_value", "price", "price_source", "currency"):
        record[key] = risk.get(key)
    return record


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
            connectors={"fake": ReplayVenue, "fake-shared": NoTouchVenue},
            order_proof=lambda connector_id, cls: None,
        ) as svc:
            for key, limits in ACCOUNTS.items():
                svc.add_account(key, environment="sandbox", fields=CREDS, **limits)
                await svc.auth(key)
            for line in lines:
                event = json.loads(line)
                record = await _apply(svc, clock, event)
                event_id = str(event["id"])
                first = events.setdefault(event_id, record)
                if first != record:
                    mismatches.append(event_id)
            day: dict[str, Any] = {}
            venue: dict[str, Any] = {}
            for key in ACCOUNTS:
                ids, notional = svc._sent_today(key, clock.now)
                day[key] = {"sent_orders": str(len(ids)), "notional": str(notional)}
                connector = svc._open[key]
                filled = sum((fill.qty * fill.price for fill in connector._fills), Decimal("0"))
                venue[key] = {
                    "orders": [
                        {
                            "client_order_id": state.client_order_id,
                            "side": state.side.value,
                            "type": state.type.value,
                            "qty": str(state.qty),
                            "limit_price": None
                            if state.limit_price is None
                            else str(state.limit_price),
                            "status": state.status.value,
                        }
                        for _, state in sorted(connector._orders.items())
                    ],
                    "writes": str(connector.transport.writes),
                    "filled_notional": str(filled),
                }
    return {
        "events": events,
        "mismatches": sorted(set(mismatches)),
        "day": day,
        "venue": venue,
    }


def main() -> int:
    lines = [line for line in sys.stdin.read().splitlines() if line.strip()]
    state = asyncio.run(replay(lines))
    sys.stdout.write(json.dumps(state, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
