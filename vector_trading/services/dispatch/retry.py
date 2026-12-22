"""Retry on another worker: ``vth jobs retry JOB --on WORKER`` (DIST-08).

A retry runs a failed, cancelled or lost job again as a new job that names the one before. Only a
compute job is retried (``job_registry.RETRYABLE``: deterministic and free of side effects), and
only a dispatchable one is placed with ``--on``: the new attempt goes through the same placement
rules as a first one, so a named worker is never swapped and a worker that cannot take it refuses
the retry with its reason. A live run, a paper session or anything that touches an account is
never retried, here or anywhere: a dropped link is no proof that it stopped.

The retry opens its job row first; :func:`opened` hands that row to the dispatch of ``--on`` in
the same call, so the attempt is one row, not two.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.dispatch.placement import AUTO, MAIN
from vector_trading.services.dispatch.rules import COMMAND_KIND, DISPATCHABLE

#: The kinds a retry may place with ``--on``: a bot's command runs again only by its schedule.
PLACEABLE = frozenset(DISPATCHABLE) - {COMMAND_KIND}

_opened: ContextVar[str | None] = ContextVar("vt_retry_job", default=None)


@contextmanager
def opened(job_id: str) -> Iterator[None]:
    """While inside, a dispatch of ``--on`` uses the row ``job_id`` instead of opening one."""
    token = _opened.set(job_id)
    try:
        yield
    finally:
        _opened.reset(token)


def opened_job() -> str | None:
    """The row a retry opened for this call, once: a nested command opens its own."""
    job_id = _opened.get()
    if job_id is not None:
        _opened.set(None)
    return job_id


def argv_on(job: dict[str, Any], on: str | None) -> list[str]:
    """The argv a retry runs: the job's own, placed with ``--on`` when one is given."""
    argv = list(job["argv"] or [])
    if on is None:
        return argv
    if job["command"] not in PLACEABLE:
        raise ConfigError(
            f"'{job['command']}' runs on the main only; retry it without --on "
            f"(--on takes {', '.join(sorted(PLACEABLE))})"
        )
    if "--on" in argv:
        raise ConfigError("the job's own arguments already name a placement")
    return [*argv, "--on", on]


def targets(home: Any, job: dict[str, Any]) -> list[dict[str, Any]]:
    """Where a retry may go, as last checked: auto, the main and each worker not revoked.

    No worker is asked here: the retry itself checks the one it is placed on."""
    from vector_trading.services.remote.nodes import node_store

    found: list[dict[str, Any]] = [
        {"target": AUTO, "name": "auto", "state": None, "last": False},
        {"target": MAIN, "name": "main", "state": "connected", "last": job["worker_id"] is None},
    ]
    if job["command"] not in PLACEABLE:
        return found[1:]
    for node in node_store(home).list_nodes():
        if node["revoked"]:
            continue
        found.append(
            {
                "target": node["id"],
                "name": node["name"],
                "state": node["state"],
                "reason": node.get("reason"),
                "last": node["id"] == job["worker_id"],
            }
        )
    return found


__all__ = ["argv_on", "opened", "opened_job", "targets"]
