"""Only ``GET`` leaves the PC while a connector checks an order or a cancel (Spec 33 section 5.2).

``demo_guard.HostTransport``, the transport of every client the core gives a connector, is a
``CheckReads`` and asks it first. ``only_reads`` opens and closes the check.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from vector_trading.connectors.errors import AccountHalted
from vector_trading.lazy import httpx

__all__ = ["CheckReads", "only_reads"]

#: True in the task that runs a connector's check, and in every task the check starts: one that
#: outlives the check still only reads.
_IN_A_CHECK: ContextVar[bool] = ContextVar("vth_connector_check", default=False)


def _check_refusal(connector_id: str, why: str) -> AccountHalted:
    error = AccountHalted(
        f"The connector '{connector_id}' may only read while it checks an order or a cancel, and "
        f"{why}. Nothing was sent. Fix the connector.",
        reason="check_only_reads",
    )
    error.details["guard"] = "venue_rules"
    return error


class CheckReads:
    """The part of a transport that refuses what is not ``GET`` while a check runs."""

    def __init__(self, connector_id: str) -> None:
        self.connector_id = connector_id
        #: One list for each check that runs now: the requests it was refused.
        self.checks: list[list[AccountHalted]] = []

    def _check_reads(self, request: httpx.Request) -> None:
        """Refuse what is not ``GET`` while a check runs, and tell the check's caller: the
        connector may hide the refusal."""
        if request.method == "GET" or not (self.checks or _IN_A_CHECK.get()):
            return
        refusal = _check_refusal(self.connector_id, f"this request is {request.method}")
        for refused in self.checks:
            refused.append(refusal)
        raise refusal


@contextmanager
def only_reads(
    connector_id: str, client: httpx.AsyncClient | None
) -> Iterator[list[AccountHalted]]:
    """While it is open, ``client`` refuses every request that is not ``GET`` before it leaves,
    whatever the order right of the account. It yields the refusals.

    ``client`` is one of ``account_client`` or ``demo_client``. Without a client of the core
    nobody can say what leaves, so nothing is checked and nothing sent.
    """
    transport = getattr(client, "_transport", None)
    if not isinstance(transport, CheckReads):
        raise _check_refusal(connector_id, "it does not have the HTTP client of the core")
    refused: list[AccountHalted] = []
    transport.checks.append(refused)
    token = _IN_A_CHECK.set(True)
    try:
        yield refused
    finally:
        _IN_A_CHECK.reset(token)
        transport.checks[:] = [other for other in transport.checks if other is not refused]
