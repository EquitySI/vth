"""The detached call registry with a fake clock (Spec 30 sections 11.3 to 11.7)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from vector_trading.services.remote.calls import CallLimitReached, DetachedCalls


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class Token:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


def _registry(clock: Clock, **limits: Any) -> DetachedCalls:
    limits.setdefault("ping", 0.05)
    return DetachedCalls(clock, **limits)


def _events(lines: Iterator[str], count: int) -> list[dict[str, Any]]:
    return [json.loads(next(lines)) for _ in range(count)]


def _finished(reg: DetachedCalls, call_id: str, device: str = "d_1", events: int = 2) -> Token:
    token = Token()
    reg.register(call_id, device, "chat send", token)
    for i in range(events - 1):
        reg.emit(call_id, {"event": "delta", "text": str(i)})
    reg.emit(call_id, {"event": "result", "ok": True})
    reg.finish(call_id)
    return token


def test_events_are_numbered_from_one_without_gaps() -> None:
    reg = _registry(Clock())
    reg.register("c_1", "d_1", "chat send", Token())
    for i in range(5):
        reg.emit("c_1", {"event": "delta", "text": str(i)})
    reg.emit("c_1", {"event": "result", "ok": True})
    reg.finish("c_1")
    events = [json.loads(line) for line in reg.lines("c_1", 0, header=False)]
    assert [e["seq"] for e in events] == [1, 2, 3, 4, 5, 6]
    assert events[-1]["event"] == "result"


def test_replay_after_n_returns_only_later_events() -> None:
    reg = _registry(Clock())
    _finished(reg, "c_1", events=5)
    found = reg.attach("c_1", "d_1", 3)
    assert found is not None
    assert (found.first, found.last, found.running, found.command) == (1, 5, False, "chat send")
    events = [json.loads(line) for line in reg.lines("c_1", 3, header=True)]
    assert events[0] == {
        "event": "attached",
        "call_id": "c_1",
        "first": 1,
        "last": 5,
        "running": False,
    }
    assert [e["seq"] for e in events[1:]] == [4, 5]


def test_after_past_the_last_event_is_refused() -> None:
    reg = _registry(Clock())
    _finished(reg, "c_1", events=2)
    with pytest.raises(ValueError, match="past the last event"):
        reg.attach("c_1", "d_1", 3)


def test_event_limit_drops_the_oldest_and_a_reader_sees_a_gap() -> None:
    reg = _registry(Clock(), max_events=3)
    _finished(reg, "c_1", events=6)
    events = [json.loads(line) for line in reg.lines("c_1", 0, header=True)]
    assert events[0]["first"] == 4
    assert events[1] == {"event": "gap", "from": 1, "to": 3}
    assert [e["seq"] for e in events[2:]] == [4, 5, 6]
    assert events[-1]["event"] == "result"


def test_byte_limit_keeps_the_newest_event_even_when_it_alone_is_larger() -> None:
    reg = _registry(Clock(), max_bytes=200)
    reg.register("c_1", "d_1", "chat send", Token())
    reg.emit("c_1", {"event": "delta", "text": "a" * 50})
    reg.emit("c_1", {"event": "delta", "text": "b" * 50})
    reg.emit("c_1", {"event": "result", "ok": True, "text": "c" * 500})
    reg.finish("c_1")
    found = reg.attach("c_1", "d_1", 0)
    assert found is not None
    assert (found.first, found.last) == (3, 3)


def test_a_finished_call_is_kept_for_the_retention_time_then_dropped() -> None:
    clock = Clock()
    reg = _registry(clock, retain=300.0)
    _finished(reg, "c_1")
    clock.now = 299.0
    assert reg.attach("c_1", "d_1", 0) is not None
    clock.now = 300.0
    assert reg.attach("c_1", "d_1", 0) is None
    assert "c_1" not in reg


def test_only_the_newest_finished_calls_of_a_device_are_kept() -> None:
    clock = Clock()
    reg = _registry(clock, per_device_finished=2)
    for i in range(4):
        clock.now = float(i)
        _finished(reg, f"c_{i}")
    _finished(reg, "c_other", device="d_2")
    assert [c in reg for c in ("c_0", "c_1", "c_2", "c_3", "c_other")] == [
        False,
        False,
        True,
        True,
        True,
    ]


def test_the_server_limit_drops_the_oldest_finished_call_first() -> None:
    clock = Clock()
    reg = _registry(clock, server_limit=2)
    _finished(reg, "c_old", device="d_1")
    clock.now = 1.0
    _finished(reg, "c_new", device="d_2")
    reg.register("c_run", "d_3", "chat send", Token())
    assert "c_old" not in reg
    assert "c_new" in reg
    assert len(reg) == 2


def test_the_server_limit_refuses_when_every_call_runs() -> None:
    reg = _registry(Clock(), server_limit=2)
    reg.register("c_1", "d_1", "chat send", Token())
    reg.register("c_2", "d_2", "chat send", Token())
    with pytest.raises(CallLimitReached) as caught:
        reg.register("c_3", "d_3", "chat send", Token())
    assert caught.value.limit == 2
    assert str(caught.value) == "the PC already keeps 2 detached calls; wait for one to finish"


def test_a_call_without_a_reader_is_cancelled_after_the_unattended_time() -> None:
    clock = Clock()
    reg = _registry(clock, unattended=600.0)
    token = Token()
    reg.register("c_1", "d_1", "chat send", token)
    lines = reg.lines("c_1", 0, header=False)
    reg.emit("c_1", {"event": "delta", "text": "x"})
    _events(lines, 1)
    clock.now = 1000.0
    assert reg.check("c_1") is None  # a reader is attached
    lines.close()  # the client went away at t=1000
    clock.now = 1599.0
    assert reg.check("c_1") is None
    assert not token.cancelled
    clock.now = 1600.0
    assert reg.check("c_1") == "unattended"
    assert token.cancelled
    assert reg.reason("c_1") == "unattended"


def test_a_detached_call_is_cancelled_after_its_lifetime_even_when_attached() -> None:
    clock = Clock()
    reg = _registry(clock, lifetime=3600.0)
    token = Token()
    reg.register("c_1", "d_1", "chat send", token)
    lines = reg.lines("c_1", 0, header=False)
    reg.emit("c_1", {"event": "delta", "text": "x"})
    _events(lines, 1)
    clock.now = 3599.0
    assert reg.check("c_1") is None
    clock.now = 3600.0
    assert reg.check("c_1") == "lifetime"
    assert token.cancelled
    lines.close()


def test_a_second_reader_replaces_the_first() -> None:
    reg = _registry(Clock())
    reg.register("c_1", "d_1", "chat send", Token())
    reg.emit("c_1", {"event": "delta", "text": "x"})
    first = reg.lines("c_1", 0, header=False)
    assert json.loads(next(first))["seq"] == 1
    second = reg.lines("c_1", 1, header=True)
    assert json.loads(next(second))["event"] == "attached"
    assert json.loads(next(first)) == {"event": "detached", "reason": "replaced"}
    with pytest.raises(StopIteration):
        next(first)
    reg.emit("c_1", {"event": "result", "ok": True})
    reg.finish("c_1")
    assert json.loads(next(second))["event"] == "result"
    with pytest.raises(StopIteration):
        next(second)


def test_a_live_reader_receives_events_emitted_from_another_thread() -> None:
    reg = _registry(Clock(), ping=5.0)
    reg.register("c_1", "d_1", "chat send", Token())
    received: list[dict[str, Any]] = []

    def read() -> None:
        received.extend(json.loads(line) for line in reg.lines("c_1", 0, header=False))

    reader = threading.Thread(target=read)
    reader.start()
    for i in range(20):
        reg.emit("c_1", {"event": "delta", "text": str(i)})
    reg.emit("c_1", {"event": "result", "ok": True})
    reg.finish("c_1")
    reader.join(timeout=5.0)
    assert not reader.is_alive()
    assert [e["seq"] for e in received] == list(range(1, 22))


def test_a_silent_call_sends_pings_that_are_not_numbered() -> None:
    reg = _registry(Clock(), ping=0.01)
    reg.register("c_1", "d_1", "chat send", Token())
    lines = reg.lines("c_1", 0, header=False)
    assert json.loads(next(lines)) == {"event": "ping"}
    reg.emit("c_1", {"event": "delta", "text": "x"})
    assert json.loads(next(lines))["seq"] == 1
    lines.close()


def test_another_device_never_finds_a_call() -> None:
    reg = _registry(Clock())
    _finished(reg, "c_1", device="d_1")
    assert reg.attach("c_1", "d_2", 0) is None
    assert reg.attach("c_unknown", "d_2", 0) is None


def test_a_revoke_cancels_running_calls_and_drops_the_device_calls() -> None:
    reg = _registry(Clock())
    _finished(reg, "c_done", device="d_1")
    _finished(reg, "c_keep", device="d_2")
    running = Token()
    reg.register("c_run", "d_1", "chat send", running)
    assert reg.revoke_device("d_1") == 1
    assert running.cancelled
    assert "c_done" not in reg
    assert reg.attach("c_run", "d_1", 0) is None
    assert reg.finish("c_run") == "revoked"
    assert "c_run" not in reg
    assert "c_keep" in reg


def test_events_after_finish_are_ignored() -> None:
    reg = _registry(Clock())
    _finished(reg, "c_1", events=2)
    reg.emit("c_1", {"event": "delta", "text": "late"})
    found = reg.attach("c_1", "d_1", 0)
    assert found is not None
    assert found.last == 2
