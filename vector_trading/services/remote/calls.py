"""Detached chat calls: bounded event buffers a phone re-attaches to (Spec 30 section 11).

The registry holds every detached call of the server process in memory. Each call has a ring
buffer of its numbered events, at most one reader, and the limits of section 11.6. Nothing here
writes to disk: stream events never leave memory (section 3.11). Every clock is injected.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

__all__ = [
    "CallLimitReached",
    "Cancellable",
    "DetachedCalls",
]

FINAL_EVENTS = frozenset({"result", "error"})


class Cancellable(Protocol):
    def cancel(self) -> None: ...


class CallLimitReached(Exception):
    """Every slot of the server-wide limit holds a running call."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"the PC already keeps {limit} detached calls; wait for one to finish")
        self.limit = limit


@dataclass
class _Call:
    call_id: str
    device_id: str
    command: str
    token: Cancellable
    started: float
    events: deque[tuple[int, str]] = field(default_factory=deque)
    size: int = 0
    seq: int = 0
    finished_at: float | None = None
    reader: int = 0
    attached: bool = False
    detached_at: float = 0.0
    reason: str | None = None


@dataclass(frozen=True)
class Attachment:
    """What an attach found: the call's command path and its buffered range."""

    command: str
    first: int
    last: int
    running: bool


class DetachedCalls:
    """The detached calls of one server process (Spec 30 sections 11.3 to 11.7)."""

    def __init__(
        self,
        clock: Callable[[], float],
        *,
        encode: Callable[[dict[str, Any]], str] = json.dumps,
        max_events: int = 4096,
        max_bytes: int = 1 << 20,
        per_device_finished: int = 4,
        server_limit: int = 32,
        unattended: float = 600.0,
        lifetime: float = 3600.0,
        retain: float = 300.0,
        ping: float = 15.0,
    ) -> None:
        self._clock = clock
        self._encode = encode
        self.max_events = max_events
        self.max_bytes = max_bytes
        self.per_device_finished = per_device_finished
        self.server_limit = server_limit
        self.unattended = unattended
        self.lifetime = lifetime
        self.retain = retain
        self.ping = ping
        self._calls: dict[str, _Call] = {}
        self._cond = threading.Condition()

    # -- producer side -------------------------------------------------------------------------

    def register(self, call_id: str, device_id: str, command: str, token: Cancellable) -> None:
        """Add a running call; drop the oldest finished call when the server limit is reached."""
        with self._cond:
            self._sweep()
            if len(self._calls) >= self.server_limit:
                finished = [c for c in self._calls.values() if c.finished_at is not None]
                if not finished:
                    raise CallLimitReached(self.server_limit)
                oldest = min(finished, key=lambda c: c.finished_at or 0.0)
                del self._calls[oldest.call_id]
            now = self._clock()
            self._calls[call_id] = _Call(call_id, device_id, command, token, now, detached_at=now)

    def emit(self, call_id: str, event: dict[str, Any]) -> None:
        """Number an event and add it to the buffer; the oldest events go past the limits."""
        with self._cond:
            call = self._calls.get(call_id)
            if call is None or call.finished_at is not None:
                return
            call.seq += 1
            line = self._encode({**event, "seq": call.seq}) + "\n"
            call.events.append((call.seq, line))
            call.size += len(line.encode("utf-8"))
            while len(call.events) > 1 and (
                len(call.events) > self.max_events or call.size > self.max_bytes
            ):
                _, dropped = call.events.popleft()
                call.size -= len(dropped.encode("utf-8"))
            self._cond.notify_all()

    def finish(self, call_id: str) -> str | None:
        """Mark a call finished; returns the reason the server cancelled it, if it did."""
        with self._cond:
            call = self._calls.get(call_id)
            if call is None:
                return None
            call.finished_at = self._clock()
            reason = call.reason
            if reason == "revoked":
                del self._calls[call_id]
            else:
                self._keep_finished(call.device_id)
            self._cond.notify_all()
            return reason

    # -- limits ----------------------------------------------------------------------------------

    def check(self, call_id: str) -> str | None:
        """The reason to cancel a running call now (``unattended`` or ``lifetime``), or None.

        The reason is recorded and the call's token is cancelled here.
        """
        with self._cond:
            call = self._calls.get(call_id)
            if call is None or call.finished_at is not None or call.reason is not None:
                return None
            now = self._clock()
            reason: str | None = None
            if now - call.started >= self.lifetime:
                reason = "lifetime"
            elif not call.attached and now - call.detached_at >= self.unattended:
                reason = "unattended"
            if reason is not None:
                call.reason = reason
                call.token.cancel()
            return reason

    def revoke_device(self, device_id: str) -> int:
        """Cancel the running calls of a revoked device and drop its finished ones."""
        with self._cond:
            count = 0
            for call in list(self._calls.values()):
                if call.device_id != device_id:
                    continue
                if call.finished_at is None:
                    if call.reason is None:
                        call.reason = "revoked"
                    call.token.cancel()
                    count += 1
                else:
                    del self._calls[call.call_id]
            self._cond.notify_all()
            return count

    def reason(self, call_id: str) -> str | None:
        """The reason the server cancelled a call (``unattended``, ``lifetime``, ``revoked``)."""
        with self._cond:
            call = self._calls.get(call_id)
            return call.reason if call is not None else None

    def is_attached(self, call_id: str) -> bool:
        """Whether a reader is attached to the call now."""
        with self._cond:
            call = self._calls.get(call_id)
            return call is not None and call.attached

    def __len__(self) -> int:
        with self._cond:
            return len(self._calls)

    def __contains__(self, call_id: object) -> bool:
        with self._cond:
            return call_id in self._calls

    def _keep_finished(self, device_id: str) -> None:
        finished = sorted(
            (
                c
                for c in self._calls.values()
                if c.device_id == device_id and c.finished_at is not None
            ),
            key=lambda c: c.finished_at or 0.0,
        )
        for call in finished[: max(0, len(finished) - self.per_device_finished)]:
            del self._calls[call.call_id]

    def _sweep(self) -> None:
        now = self._clock()
        for call in list(self._calls.values()):
            if call.finished_at is not None and now - call.finished_at >= self.retain:
                del self._calls[call.call_id]

    # -- reader side -----------------------------------------------------------------------------

    def attach(self, call_id: str, device_id: str, after: int) -> Attachment | None:
        """Look up a call of this device for an attach; None when it is not there (404).

        Raises ``ValueError`` when ``after`` is past the last event.
        """
        with self._cond:
            self._sweep()
            call = self._calls.get(call_id)
            if call is None or call.device_id != device_id or call.reason == "revoked":
                return None
            if after > call.seq:
                raise ValueError("after is past the last event of the call")
            first = call.events[0][0] if call.events else call.seq + 1
            return Attachment(call.command, first, call.seq, call.finished_at is None)

    def lines(self, call_id: str, after: int, *, header: bool) -> Iterator[str]:
        """The NDJSON lines of a reader: replay after ``after``, then live until the end.

        A new reader replaces the previous one, which ends with a ``detached`` line. When the
        reader goes away (the generator is closed) the call becomes detached, not cancelled.
        """
        with self._cond:
            call = self._calls.get(call_id)
            if call is None:
                return
            call.reader += 1
            gen = call.reader
            call.attached = True
            self._cond.notify_all()
            first = call.events[0][0] if call.events else call.seq + 1
            pending: list[str] = []
            if header:
                pending.append(
                    self._encode(
                        {
                            "event": "attached",
                            "call_id": call_id,
                            "first": first,
                            "last": call.seq,
                            "running": call.finished_at is None,
                        }
                    )
                    + "\n"
                )
        cursor = after
        try:
            yield from pending
            while True:
                out, cursor, end = self._next(call, gen, cursor)
                yield from out
                if end:
                    return
        finally:
            with self._cond:
                if call.reader == gen:
                    call.attached = False
                    call.detached_at = self._clock()

    def _next(self, call: _Call, gen: int, cursor: int) -> tuple[list[str], int, bool]:
        with self._cond:
            while True:
                if call.reader != gen:
                    line = self._encode({"event": "detached", "reason": "replaced"}) + "\n"
                    return [line], cursor, True
                if call.seq > cursor:
                    out: list[str] = []
                    first = call.events[0][0] if call.events else call.seq + 1
                    if first > cursor + 1:
                        gap = {"event": "gap", "from": cursor + 1, "to": first - 1}
                        out.append(self._encode(gap) + "\n")
                    out.extend(line for seq, line in call.events if seq > cursor)
                    return out, call.seq, False
                if call.finished_at is not None:
                    return [], cursor, True
                if not self._cond.wait(timeout=self.ping):
                    return [self._encode({"event": "ping"}) + "\n"], cursor, False
