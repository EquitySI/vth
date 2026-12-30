"""The rules of FINAL-7302 on the real code: an order without an answer is "result unknown", and vth asks
the venue what became of it by reading only (Spec 33 sections 5.6 and 5.7).

``SEND-R9``: what counts as a known result. The test writes the send journal and the order audit as the
service writes them, cuts them where a crash would, reads them back and works out from the rows that
are whole which orders have a known result.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from logic.every import Drawn, drawn, every
from vector_trading.connectors import trail
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.send_journal import SendJournal
from vector_trading.connectors.service import OrderAudit

AT = "2026-01-05T10:00:{:02}.000Z"
ORDER = {"symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.001", "limit_price": "9"}

# -- SEND-R9 ----------------------------------------------------------------------------------------

#: The two codes that say the order is surely not at the venue.
REFUSED = ("ORDER_CONSTRAINT", "ORDER_REJECTED")
CODES = (
    *REFUSED,
    "VENUE_UNAVAILABLE",
    "ORDER_UNKNOWN",
    "ORDER_DUPLICATE",
    "CONNECTOR_RATE_LIMITED",
    "CONNECTOR_AUTH_REQUIRED",
    "CONNECTOR_CONFIG",
    "CONNECTOR_HALTED",
    "SOMETHING_NEW",
    "ORDER_REJECTED_LATER",
    "",
)
#: The other rows of an id: none of them says what the venue did with the order.
OTHERS = ("dry run", "refused before", "cancel", "no result", "half an answer")


class Files(NamedTuple):
    """``orders``: the audit rows of each order in turn: ``ack``, a code of ``CODES`` or one of ``OTHERS``.
    ``journal`` and ``audit``: how many bytes a crash cut off the end of each file."""

    orders: tuple[tuple[str, ...], ...]
    journal: int = 0
    audit: int = 0


def a_row(order_id: str, says: str) -> dict[str, Any]:
    row: dict[str, Any] = {
        "at": AT.format(30),
        "action": "submit",
        "dry_run": False,
        "client_order_id": order_id,
        "request": {**ORDER, "client_order_id": order_id},
        "risk": {"order_value": "0.009"},
        "sent": True,
    }
    ack = {"venue_order_id": "7", "status": "NEW", "submitted_at": AT.format(31)}
    if says == "ack":
        return {**row, "result": ack}
    if says == "dry run":
        return {**row, "dry_run": True, "sent": False, "result": {"would_submit": True}}
    if says == "refused before":
        return {**row, "sent": False, "error": {"code": "ORDER_REJECTED", "message": "no"}}
    if says == "cancel":
        return {**row, "action": "cancel", "result": {"canceled": True}}
    if says == "no result":
        return {**row, "result": None}
    if says == "half an answer":
        return {**row, "result": {"status": "NEW"}}
    return {**row, "error": {"code": says, "message": "no"}}


def cut(lines: list[dict[str, Any]], off: int) -> tuple[bytes, int]:
    """The file with ``off`` bytes cut off its end, and how many of its lines are still whole."""
    text = [json.dumps(line, separators=(",", ":")) for line in lines]
    data = "".join(f"{line}\n" for line in text).encode()
    left = max(0, len(data) - off)
    whole, end = 0, 0
    for line in text:
        end += len(line) + 1
        whole += end - 1 <= left  # a line that lacks only its newline is whole
    return data[:left], whole


def some_files(draw: Drawn) -> Files:
    says = ("ack", *CODES, *REFUSED, *OTHERS)
    orders = tuple(
        tuple(draw.choice(says) for _ in range(draw.choice((0, 1, 1, 1, 2, 3))))
        for _ in range(draw.randint(1, 4))
    )
    return Files(
        orders, draw.choice((0, 0, 0, 1, 40, 200)), draw.choice((0, 0, 1, 2, 60, 400, 900))
    )


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("files")


FOLDER: list[Path] = []


@pytest.fixture(autouse=True)
def _folder(folder: Path) -> None:
    FOLDER[:] = [folder]


@every(
    drawn(some_files),
    Files((("VENUE_UNAVAILABLE",), ("ORDER_REJECTED",))),  # d-1 is unknown, d-2 is known
    Files(((),)),
    Files((("ORDER_REJECTED", "VENUE_UNAVAILABLE"), ("ORDER_REJECTED", "ORDER_CONSTRAINT"))),
    Files((("VENUE_UNAVAILABLE", "ack"), ("ack", "ORDER_UNKNOWN"))),
    Files((("SOMETHING_NEW",), ("refused before",), ("dry run", "cancel"))),
    Files((("VENUE_UNAVAILABLE",), ("ack",)), journal=1),
    Files((("ack",), ("ORDER_REJECTED",)), audit=2),
)
def test_send_r9_no_answer_is_unknown(files: Files) -> None:
    ids = [f"d-{number}" for number in range(1, len(files.orders) + 1)]
    lines = [
        {
            "v": 1,
            "client_order_id": order_id,
            "at": AT.format(number),
            "order_value": "0.009",
            "request": {**ORDER, "client_order_id": order_id},
        }
        for number, order_id in enumerate(ids)
    ]
    rows = [
        (order_id, says)
        for order_id, answers in zip(ids, files.orders, strict=True)
        for says in answers
    ]
    journal = SendJournal(FOLDER[0] / "a.sends.jsonl")
    kept, _ = cut(lines, files.journal)
    journal.path.write_bytes(kept)
    data, whole = cut([a_row(*row) for row in rows], files.audit)
    journal.audit.write_bytes(data)

    try:
        sends = journal.read()
    except ConnectorConfigError:
        sends = {}
    listed = [
        row["client_order_id"]
        for row in trail.unknown_orders(sends, OrderAudit(journal.audit).read(), {})
        if row["state"] == trail.RESULT_UNKNOWN
    ]

    expected = []
    for order_id in ids:
        said = [says for row_id, says in rows[:whole] if row_id == order_id]
        ends = [s for s in said if s not in ("ack", "dry run", "refused before", "cancel")]
        handed_over = order_id in sends or "ack" in said or bool(ends)
        known = "ack" in said or (bool(ends) and all(end in REFUSED for end in ends))
        if handed_over and not known:
            expected.append(order_id)
    assert listed == expected, (
        f"SEND-R9: {files}: expected {expected} as result unknown, got {listed}"
    )
