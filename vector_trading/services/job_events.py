"""The event file of a durable job and the reader that attaches to it (Spec 28 section 3.1).

A durable stream writes each event, numbered by ``seq`` from 1, to ``<data>/jobs/<id>.ndjson``.
Past ``max_events`` events or ``max_bytes`` bytes the file keeps no more events but the final
one, so a reader sees a ``gap`` and still gets the end. Only a call of the person's own machine
writes the file: a remote call's events stay off disk ([Spec 30](30_MOBILE_REMOTE.md) section 3.11).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from vector_trading.services.job_registry import TERMINAL, JobRegistry, kept_result

MAX_EVENTS = 4096
MAX_BYTES = 2 << 20
POLL_SECONDS = 0.25
FINAL_EVENTS = frozenset({"result", "error"})


class EventFile:
    """Appends the numbered events of one job; thread safe."""

    def __init__(
        self,
        path: Path,
        encode: Callable[[Any], str],
        max_events: int = MAX_EVENTS,
        max_bytes: int = MAX_BYTES,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._encode = encode
        self._max_events = max_events
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        self.seq = 0
        self._kept = 0
        self._bytes = 0
        self._file = open(path, "a", encoding="utf-8")  # noqa: SIM115  (closed by close())

    def append(self, event: dict[str, Any]) -> dict[str, Any]:
        """Number ``event``, keep it when it fits (always when it is final); return it numbered."""
        with self._lock:
            self.seq += 1
            numbered = {**event, "seq": self.seq}
            line = self._encode(numbered) + "\n"
            final = event.get("event") in FINAL_EVENTS
            fits = self._kept < self._max_events and self._bytes + len(line) <= self._max_bytes
            if (fits or final) and not self._file.closed:
                self._file.write(line)
                self._file.flush()
                self._kept += 1
                self._bytes += len(line)
            return numbered

    def close(self) -> None:
        with self._lock:
            self._file.close()


def _read_from(path: Path, offset: int) -> tuple[list[dict[str, Any]], int]:
    """The whole lines of ``path`` after byte ``offset``, and the new offset."""
    try:
        with open(path, "rb") as handle:
            handle.seek(offset)
            raw = handle.read()
    except OSError:
        return [], offset
    end = raw.rfind(b"\n")
    if end < 0:
        return [], offset
    events = []
    for line in raw[: end + 1].splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events, offset + end + 1


def follow(
    registry: JobRegistry,
    job_id: str,
    after: int = 0,
    *,
    gone: Callable[[], bool] = lambda: False,
    poll: float = POLL_SECONDS,
    header: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """The events of a job after ``after``, then the live ones until its end.

    A job with no event file (not durable) yields its kept envelope when it ends; a job that
    ended ``lost`` without a final event yields an ``error`` event ``LOST``. Stops early when
    ``gone()`` turns true.
    """
    job = registry.get(job_id)
    if job is None:
        return
    path = registry.event_path(job_id)
    yield {
        "event": "attached",
        "job_id": job_id,
        "command": job["command"],
        "running": job["state"] not in TERMINAL,
        **(header or {}),
    }
    offset = 0
    last = after
    final_seen = False
    ending = False
    while True:
        events, offset = _read_from(path, offset)
        for event in events:
            seq = event.get("seq")
            if not isinstance(seq, int) or seq <= last:
                continue
            if seq > last + 1:
                yield {"event": "gap", "from": last + 1, "to": seq - 1}
            last = seq
            final_seen = final_seen or event.get("event") in FINAL_EVENTS
            yield event
        if final_seen:
            return
        if ending:
            yield _end_event(registry, job)
            return
        current = registry.get(job_id)
        if current is None:
            return
        job = current
        if job["state"] in TERMINAL:
            ending = True  # read the file once more: the final event may have just landed
            continue
        if gone():
            return
        time.sleep(poll)


def _end_event(registry: JobRegistry, job: dict[str, Any]) -> dict[str, Any]:
    envelope = kept_result(job) or registry.remembered(job["id"])
    if envelope is not None:
        return {"event": "result" if envelope.get("ok") else "error", **envelope}
    error = job.get("error") or {}
    code = str(error.get("code") or job["state"].upper())
    return {
        "event": "error",
        "ok": False,
        "error": {
            "code": "LOST" if job["state"] == "lost" else code,
            "message": f"job {job['id']} ended {job['state']}; its result is not kept",
            "details": {"job_id": job["id"], "state": job["state"]},
        },
    }


def wait(
    registry: JobRegistry,
    job_id: str,
    gone: Callable[[], bool] = lambda: False,
    poll: float = POLL_SECONDS,
) -> dict[str, Any] | None:
    """The envelope of a job once it ends (as :func:`follow` ends it), or None when gone."""
    while True:
        job = registry.get(job_id)
        if job is None:
            return None
        if job["state"] in TERMINAL:
            event = _end_event(registry, job)
            return {k: v for k, v in event.items() if k != "event"}
        if gone():
            return None
        time.sleep(poll)


__all__ = ["MAX_BYTES", "MAX_EVENTS", "EventFile", "follow", "wait"]
