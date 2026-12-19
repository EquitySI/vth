"""The main's check of the workers it added (UX11-02, Spec 28 section 3.2).

:func:`ask` runs ``nodes ready`` at a worker over the link it was paired on (the token and the
pinned fingerprint of ``node_client.call``) and says what came back; :func:`record` writes it, and
keeps the facts of a good report (``nodes.NodeStore.ready_seen``). ``nodes status``, ``nodes
ready ID`` and placement ask once.

:class:`NodeWatch` asks every :data:`INTERVAL` seconds on ``vth serve`` (a main's, not a worker's)
so the lists show the state without a person asking:

- ``checking``: a worker that was not connected is being asked now;
- ``reconnecting``: a connected worker did not answer; the reason says the try, ``try k of 5``;
- ``unverifiable``: it did not answer :data:`TRIES` times in a row, or never answered since it was
  unverifiable. The facts it last reported stay, as of ``last_ready_at``.

It dials no address but the URLs of the workers a person added.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.remote import nodes

INTERVAL = 30.0
TRIES = 5
#: The states a worker keeps its tries in: a miss here is a reconnect, not an unknown.
LINKED = ("connected", "reconnecting")

log = logging.getLogger(__name__)

Ask = Callable[[Path, dict[str, Any]], tuple[str, str | None, dict[str, Any] | None]]


def ask(home: Path, node: dict[str, Any]) -> tuple[str, str | None, dict[str, Any] | None]:
    """``(state, reason, report)`` of one ``nodes ready`` call to a worker."""
    from vector_trading.services.remote import node_client

    state, reason, report = "connected", None, None
    try:
        envelope = node_client.call(home, node, ["nodes", "ready"])
        report = envelope.get("data") if envelope.get("ok") else None
        if not isinstance(report, dict):
            state, reason = "incompatible", "the worker did not give a ready report"
        elif report.get("node_id") != node["id"]:
            state, reason = "incompatible", "another node answers at this address"
        else:
            nodes.check_protocol(int(report.get("protocol") or 0), "worker", "main")
    except node_client.NodeRevoked as exc:
        state, reason = "revoked", str(exc)
    except node_client.NodeUnreachable as exc:
        state, reason = "unverifiable", str(exc)
    except nodes.VersionRefused as exc:
        state, reason = "incompatible", str(exc)
    except ConfigError as exc:
        state, reason = "unverifiable", str(exc)
    return state, reason, report


def record(
    home: Path, node_id: str, state: str, reason: str | None, report: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Write a check's answer; returns the worker as stored now."""
    store = nodes.node_store(home)
    version = report.get("version") if isinstance(report, dict) else None
    store.checked(node_id, state, reason, version)
    if state == "connected" and isinstance(report, dict):
        store.ready_seen(node_id, report)
    return store.get(node_id)


class NodeWatch:
    """Asks every active worker every ``interval`` seconds, in a daemon thread."""

    def __init__(
        self,
        home: Path,
        interval: float = INTERVAL,
        tries: int = TRIES,
        asker: Ask = ask,
    ) -> None:
        self.home = home
        self.interval = interval
        self.tries = tries
        self._ask = asker
        self._missed: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> list[dict[str, Any]]:
        """Ask each active worker once; returns them as stored after the check. A home that
        never paired anything has no store, and none is made here."""
        if not (self.home.resolve() / "remote" / "remote.sqlite3").is_file():
            return []
        store = nodes.node_store(self.home)
        seen: list[dict[str, Any]] = []
        for node in store.list_nodes():
            if node["revoked"] or self._stop.is_set():
                continue
            seen.append(self._check(store, node))
        return seen

    def _check(self, store: nodes.NodeStore, node: dict[str, Any]) -> dict[str, Any]:
        linked = node["state"] in LINKED
        if not linked:
            store.checked(node["id"], "checking", "asking the worker now")
        state, reason, report = self._ask(self.home, node)
        if state == "unverifiable" and linked:
            missed = self._missed.get(node["id"], 0) + 1
            self._missed[node["id"]] = missed
            if missed < self.tries:
                state = "reconnecting"
                reason = f"no answer to try {missed} of {self.tries}: {reason}"
            else:
                reason = f"no answer to {self.tries} tries: {reason}"
        elif state != "unverifiable":
            self._missed.pop(node["id"], None)
        return record(self.home, node["id"], state, reason, report) or node

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # a broken store must not end the server's watch
                log.exception("the check of the workers failed")
            self._stop.wait(self.interval)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="vt-node-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)


__all__ = ["INTERVAL", "TRIES", "NodeWatch", "ask", "record"]
