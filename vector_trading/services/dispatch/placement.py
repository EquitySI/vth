"""Where a job runs: the placement rules of the distributed-mode plan (DIST-04).

1. A worker named with ``--on NAME`` wins and is never swapped: when it cannot take the job the
   job is refused with the reason, not moved.
2. ``--on auto``: the only ready worker; with none ready, the main (every dispatchable kind may run
   there); with several ready, the person is asked once to name one.
3. A worker that did not answer is ``unverifiable``: it was not checked, so nothing is said to be
   missing on it.

The reason of the choice is kept on the job (``placement``). Nothing is placed on a worker unless
the person asked with ``--on``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from vector_trading.errors import ConfigError

AUTO = "auto"
MAIN = "main"


@dataclass(frozen=True)
class Candidate:
    """A worker as checked now: its state and, when it answered, whether it can take the job."""

    node: dict[str, Any]
    state: str
    reason: str | None = None
    verdict: dict[str, Any] | None = None

    @property
    def ready(self) -> bool:
        return self.state == "connected" and bool(self.verdict and self.verdict["ok"])

    def why_not(self) -> str:
        if self.state != "connected":
            reason = f": {self.reason}" if self.reason else ""
            return f"{self.state}{reason}; it was not checked, so nothing is known missing there"
        reasons = (self.verdict or {}).get("reasons") or ["not ready"]
        return "; ".join(str(r) for r in reasons)


@dataclass(frozen=True)
class Placement:
    target: str  # "main" or a worker's node id
    reason: str
    node: dict[str, Any] | None = None
    send: list[dict[str, Any]] = field(default_factory=list)


class PlacementRefused(ConfigError):  # type: ignore[misc]
    """No place for the job; ``details.reasons`` says why, per worker."""

    def __init__(self, message: str, reasons: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.details = {"reasons": reasons or {}}


def find(nodes: list[dict[str, Any]], name: str) -> dict[str, Any]:
    """The worker an ``--on`` value names, by node id or by its name."""
    by_id = [n for n in nodes if n["id"] == name]
    if by_id:
        return by_id[0]
    by_name = [n for n in nodes if n["name"] == name and not n["revoked"]]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        ids = ", ".join(n["id"] for n in by_name)
        raise PlacementRefused(f"several workers are named '{name}' ({ids}); give the node id")
    raise PlacementRefused(f"no worker '{name}'; list them with: vth nodes list")


def place(
    kind: str,
    on: str,
    nodes: list[dict[str, Any]],
    check: Callable[[dict[str, Any]], Candidate],
) -> Placement:
    """Choose where ``kind`` runs for ``--on on`` among the main's added ``nodes``."""
    if on == MAIN:
        return Placement(MAIN, "main: named by you")
    if on != AUTO:
        node = find(nodes, on)
        if node["revoked"]:
            raise PlacementRefused(f"worker {node['id']} is revoked; add it again to use it")
        found = check(node)
        if not found.ready:
            raise PlacementRefused(
                f"worker {node['name']} ({node['id']}) cannot take this {kind}: {found.why_not()}",
                {node["id"]: found.why_not()},
            )
        send = list((found.verdict or {}).get("send") or [])
        return Placement(node["id"], f"named by you: {node['name']}", node, send)
    active = [n for n in nodes if not n["revoked"]]
    checked = [check(n) for n in active]
    ready = [c for c in checked if c.ready]
    if len(ready) == 1:
        chosen = ready[0]
        send = list((chosen.verdict or {}).get("send") or [])
        name = chosen.node["name"]
        return Placement(chosen.node["id"], f"only ready worker: {name}", chosen.node, send)
    if len(ready) > 1:
        names = ", ".join(f"{c.node['name']} ({c.node['id']})" for c in ready)
        raise PlacementRefused(
            f"several workers are ready: {names}; name one with --on",
            {c.node["id"]: "ready" for c in ready},
        )
    why = {c.node["id"]: c.why_not() for c in checked}
    if not active:
        return Placement(MAIN, "main: no worker added")
    detail = "; ".join(f"{node_id}: {text}" for node_id, text in why.items())
    return Placement(MAIN, f"main: no worker ready ({detail})")


__all__ = ["AUTO", "MAIN", "Candidate", "Placement", "PlacementRefused", "find", "place"]
