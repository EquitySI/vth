"""One order is sent at most once, and nothing after a halt (Spec 43 section 3.13), on the real
``ConnectorService.submit``: ``SEND-R1`` to ``SEND-R3``."""

from __future__ import annotations

import os
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from logic.caps_cases import RUN, SYMBOL, TARGET, Desk


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """What a power cut keeps is a matter of ``send_world``, which counts each ``fsync`` itself."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


def order(name: str, **more: Any) -> dict[str, Any]:
    values = {"client_order_id": name, "symbol": SYMBOL, "side": "BUY", "type": "LIMIT"}
    return values | {"qty": "1", "limit_price": "10"} | more


# -- SEND-R1 -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\r", "\n"])
def test_send_r1_a_note_with_a_line_break_of_any_kind_gets_the_first_answer_again(
    mark: str,
) -> None:
    """The audit is one row a line, and only a newline ends a line."""
    desk = Desk()
    try:
        desk.caps(max_order_value=Decimal(100))
        noted = order("n-1", note=f"a{mark}b")
        first = RUN(desk.service.submit(TARGET, noted, dry_run=False))["ack"]
        again = RUN(desk.service.submit(TARGET, noted, dry_run=False))["ack"]
        assert again == first | {"duplicate": True}
        assert desk.writes() == 1
        assert [row["request"]["note"] for row in desk.service.audit(TARGET).read()] == [
            f"a{mark}b"
        ] * 2
    finally:
        desk.close()
