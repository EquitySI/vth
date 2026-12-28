"""Replay recorded days of fill pages through the real ``ConnectorService`` (DRIFT-03).

    python tests/python/fill_journal_replay.py < tests/golden/fill_journal/day.pages.jsonl
    python tests/python/fill_journal_replay.py --connector dnse-sandbox \\
        < tests/golden/fill_journal/dnse_days.pages.jsonl

Each JSON line is one fills read: ``reader`` (who read it), ``at`` (the service clock), ``cursor``
(the input cursor) and ``page`` (the venue's answer, as ``FillsPage.to_dict()`` writes it). The
venue answers each read with its recorded page; a read whose input cursor is not the recorded one
is a mismatch. The service runs on a ``MemoryStore``, a temporary home and the in-memory fake under
the id of ``--connector``; nothing leaves the process. With ``--home`` the journal stays in that
folder, so the next run goes on as a new process does. The end state is printed as one JSON object with sorted keys: the
journal's fills (every key but ``read_at``), its line and unreadable counts, the state, and the
reads whose returned page differed from the venue's page under ``mismatches``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Fill, FillsPage
from vector_trading.connectors.service import ConnectorService

CREDS = {"api_key": "replay-key-1234", "api_secret": "replay-secret-1234"}
OPENED_AT = "2026-11-24T08:59:00Z"


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _stamp(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat().replace("+00:00", "Z")


def _fill(row: Mapping[str, str]) -> Fill:
    money = {key: Decimal(row[key]) for key in ("qty", "price", "fee")}
    return Fill(**{**row, **money, "at": _time(row["at"])})  # type: ignore[arg-type]


class Clock:
    def __init__(self) -> None:
        self.now = _time(OPENED_AT)

    def __call__(self) -> datetime:
        return self.now


class ReplayVenue(FakeConnector):
    """The fake in memory, answering each fills read with the page recorded for it."""

    event: ClassVar[Mapping[str, Any] | None] = None
    wrong_cursor: ClassVar[list[str]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["root"] = None
        super().__init__(*args, **kwargs)

    async def fills_since(self, cursor: str | None) -> FillsPage:
        self.require_authenticated()
        recorded = ReplayVenue.event
        assert recorded is not None
        if recorded["cursor"] != cursor:
            ReplayVenue.wrong_cursor.append(str(recorded["at"]))
        page = recorded["page"]
        fills = tuple(_fill(row) for row in page["fills"])
        return FillsPage(fills, page["cursor"])


async def replay(lines: list[str], connector: str, home: Path) -> dict[str, Any]:
    account = f"{connector}:main"
    venue = type("Venue", (ReplayVenue,), {"id": connector})
    clock = Clock()
    mismatches: list[str] = []
    ReplayVenue.wrong_cursor = []
    async with ConnectorService(
        home,
        store=MemoryStore(),
        clock=clock,
        connectors={connector: venue},
        order_proof=lambda connector_id, cls: None,
    ) as svc:
        svc.add_account(account, environment="sandbox", fields=CREDS)
        await svc.auth(account)
        for line in lines:
            event = json.loads(line)
            clock.now = _time(str(event["at"]))
            ReplayVenue.event = event
            returned = await svc.fills(account, event["cursor"])
            if returned != event["page"]:
                mismatches.append(str(event["at"]))
        journal = svc.fill_journal(account)
        rows, unreadable = journal.read()
        state = journal.state()
        written = len(journal.path.read_bytes().splitlines())
    return {
        "fills": [{key: value for key, value in row.items() if key != "read_at"} for row in rows],
        "lines": written,
        "unreadable": unreadable,
        "state": {
            "cursor": state.cursor,
            "anchor": state.anchor,
            "since": _stamp(state.since),
            "read_through": _stamp(state.read_through),
        },
        "mismatches": sorted(set(mismatches + ReplayVenue.wrong_cursor)),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--connector", default="fake")
    parser.add_argument("--home", type=Path)
    options = parser.parse_args()
    lines = [line for line in sys.stdin.read().splitlines() if line.strip()]
    with tempfile.TemporaryDirectory() as folder:
        home = options.home or Path(folder)
        state = asyncio.run(replay(lines, options.connector, home))
    sys.stdout.write(json.dumps(state, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
