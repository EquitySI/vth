"""Jobs: long actions on a thread pool with progress events and cancellation (Spec 26 section 5.1).

Rust releases the GIL, so two backtests overlap inside Rust and interleave only in the user's
Python alpha. A job has a ``CancelToken``, a bounded buffer of events that is replayed to a late
subscriber, and a state.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from vector_trading import _core
from vector_trading.errors import CancelledError

TERMINAL = {"succeeded", "failed", "cancelled"}


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Job:
    """One running or finished action."""

    def __init__(self, kind: str, label: str) -> None:
        self.id = "j_" + uuid.uuid4().hex[:8]
        self.kind = kind
        self.label = label
        self.state = "queued"
        self.progress: float = 0.0
        self.started: str | None = None
        self.finished: str | None = None
        self.result: dict[str, Any] | None = None
        self.error: dict[str, Any] | None = None
        #: Of a live feed: why the last question to its source got no answer; ``None`` after an
        #: answer, empty before the first one. The supervisor of the follow list reads it.
        self.trouble: str | None = ""
        self.cancel_token = _core.CancelToken()
        self._events: deque[tuple[int, str, dict[str, Any]]] = deque(maxlen=500)
        self._next = 1
        self._cond = threading.Condition()

    def emit(self, event: str, data: dict[str, Any]) -> None:
        with self._cond:
            self._events.append((self._next, event, {"job_id": self.id, **data}))
            self._next += 1
            self._cond.notify_all()

    def set_state(self, state: str, **data: Any) -> None:
        self.state = state
        if state == "running":
            self.started = _now()
        if state in TERMINAL:
            self.finished = _now()
        self.emit("state", {"state": state, "at": _now(), **data})

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "state": self.state,
            "progress": self.progress,
            "started": self.started,
            "finished": self.finished,
            "result": self.result,
            "error": self.error,
        }

    def events(
        self, after: int = 0, timeout: float = 15.0
    ) -> Iterator[tuple[int, str, dict[str, Any]] | None]:
        """Yield buffered events after id ``after`` and then new ones until the job ends.
        Yields ``None`` as a keep-alive when nothing arrives for ``timeout`` seconds."""
        last = after
        while True:
            with self._cond:
                pending = [e for e in self._events if e[0] > last]
                if not pending and self.state not in TERMINAL:
                    self._cond.wait(timeout)
                    pending = [e for e in self._events if e[0] > last]
                done = self.state in TERMINAL
            if not pending:
                if done:
                    return
                yield None
                continue
            for item in pending:
                last = item[0]
                yield item
            if done and last >= self._next - 1:
                return


class JobManager:
    """Runs jobs on a thread pool."""

    def __init__(self, max_jobs: int = 4) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max(1, max_jobs), thread_name_prefix="vt-job")
        self._jobs: dict[str, Job] = {}
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

    def submit(
        self,
        kind: str,
        label: str,
        work: Callable[[Job], dict[str, Any]],
        dedicated: bool = False,
    ) -> Job:
        """Queue ``work(job)``; it returns the result summary (the ``result`` event body).
        A ``dedicated`` job (a live feed that runs until cancelled) gets its own thread so it
        never takes a worker from the pool."""
        job = Job(kind, label)
        with self._lock:
            self._jobs[job.id] = job
            for old in [j for j in self._jobs.values() if j.state in TERMINAL][:-200]:
                self._jobs.pop(old.id, None)
        job.set_state("queued")

        def run() -> None:
            if job.cancel_token.cancelled:
                job.set_state("cancelled")
                return
            job.set_state("running")
            began = time.monotonic()
            try:
                job.result = work(job)
                job.progress = 100.0
                job.emit("result", {"kind": kind, **(job.result or {})})
                job.set_state("succeeded", duration_ms=int((time.monotonic() - began) * 1000))
            except CancelledError:
                job.set_state("cancelled")
            except Exception as exc:
                if job.cancel_token.cancelled:
                    # A cancelled job whose work failed on the way out (a feed whose dataset was
                    # deleted mid-poll) was stopped, not broken.
                    job.set_state("cancelled")
                    return
                job.error = {"kind": type(exc).__name__, "message": str(exc)}
                job.emit("error", {"error": job.error})
                job.set_state("failed")

        if dedicated:
            thread = threading.Thread(target=run, name=f"vt-{job.id}", daemon=True)
            with self._lock:
                self._threads = [t for t in self._threads if t.is_alive()] + [thread]
            thread.start()
        else:
            self._pool.submit(run)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list(self, state: str | None = None) -> list[Job]:
        jobs = list(self._jobs.values())
        return [j for j in jobs if state in (None, j.state)][::-1]

    def cancel(self, job_id: str) -> Job | None:
        job = self.get(job_id)
        if job and job.state not in TERMINAL:
            job.cancel_token.cancel()
            if job.state == "queued":
                job.set_state("cancelled")
        return job

    def shutdown(self, timeout: float = 10.0) -> None:
        """Cancel every job and wait (at most ``timeout`` seconds in all) for the dedicated
        threads to end, so none outlives the manager and keeps writing under its home."""
        for job in list(self._jobs.values()):
            if job.state not in TERMINAL:
                job.cancel_token.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)
        deadline = time.monotonic() + timeout
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
