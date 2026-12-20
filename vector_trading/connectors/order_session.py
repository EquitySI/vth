"""The order session a real submit needs, checked before its order id is reserved (Spec 33 5.6).

Some venues sign orders with a session that lapses on its own, apart from the signed-in state:
DNSE's trading token lives 8 hours. Such a connector offers ``require_order_session``, which
raises the connector's own ``AuthRequired`` once that session has lapsed on the clock the
service hands it, and does nothing while it is live. The service calls it in the guard and once
more right before the send journal line, so a lapsed session reserves no id, counts toward no
cap and sends nothing. The connector checks the same session again when it sends.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class OrderSession(Protocol):
    """A connector whose orders need a session with its own expiry."""

    def require_order_session(self) -> None:
        """Raise ``AuthRequired`` when the order session has lapsed; otherwise nothing."""


def require_order_session(connector: object) -> None:
    """Raise the connector's ``AuthRequired`` when its order session has lapsed.

    A connector without an order session of its own has nothing to check here.
    """
    if isinstance(connector, OrderSession):
        connector.require_order_session()
