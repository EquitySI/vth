"""The ``orderLinkId`` of a core ``client_order_id``, and the core id a link stands for.

Both halves reach these names through :mod:`wire`, which re-exports them. Pure: no ``httpx``, no
clock, no disk, no randomness. The rule is written out in ``NOTES.md``.
"""

from __future__ import annotations

import re

__all__ = ["ORDER_LINK_ID_RE", "client_order_id_of", "order_link_id"]

#: ``orderLinkId``: up to 36 letters, digits, dashes and underscores (Place order page). A core
#: ``client_order_id`` goes as :func:`order_link_id` gives it: unchanged, or shortened. One it
#: gives no link for is refused before any request.
ORDER_LINK_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,36}")

_LINK_ID_MAX = 36
#: Starts a link id that stands for ``<connector>-`` and the rest of a core id.
_SHORT_MARK = "_"


def client_order_id_of(connector_id: str, order_link_id: str) -> str:
    """The core ``client_order_id`` an ``orderLinkId`` stands for, from the link alone.

    A link that starts with ``_`` and gives more than 36 characters once ``<connector_id>-``
    replaces the ``_`` is that longer id, which could not have been sent as it is. Any other
    link is the id itself.
    """
    if order_link_id.startswith(_SHORT_MARK):
        core_id = f"{connector_id}-{order_link_id.removeprefix(_SHORT_MARK)}"
        if len(core_id) > _LINK_ID_MAX:
            return core_id
    return order_link_id


def order_link_id(connector_id: str, client_order_id: str) -> str | None:
    """The ``orderLinkId`` to send for a core id, or ``None`` when Bybit cannot take it.

    The id itself when it fits and reads back as itself; else, for an id that starts with
    ``<connector_id>-``, ``_`` and the rest when that fits. :func:`client_order_id_of` gives the
    core id back, so no two ids share a link id.
    """
    unchanged = client_order_id_of(connector_id, client_order_id) == client_order_id
    if unchanged and ORDER_LINK_ID_RE.fullmatch(client_order_id):
        return client_order_id
    prefix = f"{connector_id}-"
    if client_order_id.startswith(prefix):
        link = f"{_SHORT_MARK}{client_order_id.removeprefix(prefix)}"
        if ORDER_LINK_ID_RE.fullmatch(link):
            return link
    return None
