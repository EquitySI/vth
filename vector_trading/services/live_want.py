"""The standing request of a live session: what a person asked for (Spec 33 section 14.9).

``<stem>.live.want.json`` says whether the account's session should run, and exactly what it
runs. It outlives the process of the session, a crash and a reboot. ``live start``, ``live stop``
and a final end change ``wanted``; nothing else does. ``rev`` rises by one with each start or stop,
so a runner or a supervisor that still holds an earlier request changes nothing.

``foreground`` is there, and true, when the session runs in a terminal that a person holds
(``live start --foreground``). Such a session never comes back by itself.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final

from vector_trading.connectors import account_files
from vector_trading.connectors.errors import RateLimited
from vector_trading.connectors.service import AccountRef, utc_now
from vector_trading.errors import ConfigError
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.live_session_base import (
    STATE,
    Options,
    Plan,
    SessionRefused,
    write_synced,
)
from vector_trading.services.paper import _iso, _parse

__all__ = ["CRASH_WINDOW", "OPTIONS", "Want"]

#: Crashes older than this are not counted any more.
CRASH_WINDOW: Final = timedelta(minutes=60)
#: The options of ``live start`` that a comeback uses again.
OPTIONS: Final = ("alpha", "dataset", "max_order_value", "max_orders_per_bar", "poll")
_KEYS: Final = frozenset({"v", "wanted", "rev", "options", "plan", "by", "at", "crashes", "ended"})
_PLAN: Final = frozenset(Plan.__dataclass_fields__)
_LOCK_WAIT: Final = 10.0


class Want:
    """The standing request of one account."""

    def __init__(
        self,
        home: Path,
        ref: AccountRef,
        *,
        clock: Callable[[], datetime] = utc_now,
        lock_wait: float = _LOCK_WAIT,
    ) -> None:
        root = Path(home) / "connectors"
        self.path = account_files.account_file(root, ref.connector, ref.account, ".live.want.json")
        self.lock = account_files.lock_file(root, ref.connector, ref.account, ".live.want.lock")
        self._key, self._clock, self._lock_wait = ref.key, clock, lock_wait

    def read(self) -> dict[str, Any] | None:
        """The request; ``None`` when nobody made one; ``LIVE_SESSION_STATE`` if unreadable."""
        try:
            found = json.loads(self.path.read_bytes())
            _check(found)
            return dict(found)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
            pass
        raise SessionRefused(
            STATE,
            f"the request {self.path.name} in the connectors folder of the vth home cannot be "
            "read, so it is not known whether the session should run. Nothing was started or "
            f"sent. Move the file away, then run 'vth live start {self._key}' again.",
        )

    def ask_running(
        self, options: Options, plan: Plan, by: str, *, foreground: bool = False
    ) -> dict[str, Any]:
        """A start: a new request with this plan. Earlier crashes and ends do not count for it."""
        with self._held():
            before = self.read()
            return self._write(
                {
                    "v": 1,
                    "wanted": "running",
                    "rev": 1 if before is None else before["rev"] + 1,
                    "options": {name: getattr(options, name) for name in OPTIONS},
                    "plan": asdict(plan),
                    "by": by,
                    "at": _iso(self._clock()),
                    "crashes": [],
                    "ended": None,
                    **({"foreground": True} if foreground else {}),
                }
            )

    def ask_stopped(self, rev: int, by: str) -> dict[str, Any]:
        """A stop, and it always wins: also over a request that is newer than ``rev``.

        ``rev`` is the request the caller knows of (0: none). The new one is above it even when
        the file is gone, so a runner of ``rev`` sees that it is not the current one.
        """
        with self._held():
            before = self.read() or {"options": None, "plan": None, "crashes": [], "ended": None}
            return self._write(
                {
                    **before,
                    "v": 1,
                    "wanted": "stopped",
                    "rev": max(before.get("rev", 0), rev) + 1,
                    "by": by,
                    "at": _iso(self._clock()),
                }
            )

    def end(self, rev: int, stop: Mapping[str, Any]) -> bool:
        """The session of ``rev`` ended for good: it does not come back.

        ``stop`` holds the ``code`` and the ``message``. ``False``, and nothing changes, when
        ``rev`` is not the current request or that request is stopped already.
        """
        ended = {"code": stop["code"], "message": stop["message"], "at": _iso(self._clock())}
        return self._change(rev, lambda now: {**now, "wanted": "stopped", "ended": ended})

    def crashed(self, rev: int, now: datetime) -> bool:
        """The runner of ``rev`` died at ``now``. ``False``, and nothing changes, as in ``end``.

        A time after ``now`` (the clock went back) stays counted: that is the careful side.
        """
        return self._change(
            rev,
            lambda want: {
                **want,
                "crashes": [
                    *(at for at in want["crashes"] if now - _parse(at) <= CRASH_WINDOW),
                    _iso(now),
                ],
            },
        )

    def _change(self, rev: int, change: Callable[[dict[str, Any]], dict[str, Any]]) -> bool:
        with self._held():
            found = self.read()
            if found is None or found["rev"] != rev or found["wanted"] != "running":
                return False
            self._write(change(found))
            return True

    def _write(self, want: dict[str, Any]) -> dict[str, Any]:
        """Write what ``read`` accepts, or nothing."""
        try:
            _check(want)
            data = json.dumps(want, sort_keys=True, allow_nan=False)
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            raise ConfigError(
                f"the request of '{self._key}' cannot be stored ({exc}). Nothing was started."
            ) from exc
        write_synced(self.path, (data + "\n").encode())
        return want

    @contextmanager
    def _held(self) -> Iterator[None]:
        lock = FileLock(self.lock)
        deadline = time.monotonic() + self._lock_wait
        while not lock.try_acquire():
            if time.monotonic() >= deadline:
                raise RateLimited(
                    f"another process is changing the request of '{self._key}'. Nothing was "
                    "changed. Retry in a second.",
                    retry_after=1,
                )
            time.sleep(0.05)
        try:
            yield
        finally:
            lock.release()


def _check(want: Any) -> None:
    """Raise unless ``want`` is a whole request. A session that runs has every limit."""
    crashes, ended = want["crashes"], want["ended"]
    _need(set(want) - {"foreground"} == _KEYS and type(want["v"]) is int and want["v"] == 1)
    _need(want.get("foreground", True) is True)
    _need(want["wanted"] in ("running", "stopped"))
    _need(type(want["rev"]) is int and want["rev"] >= 1)
    _need(isinstance(want["by"], str) and isinstance(crashes, list))
    for at in (want["at"], *crashes):
        _parse(at)
    if ended is not None:
        _need(set(ended) == {"code", "message", "at"} and want["wanted"] == "stopped")
        _need(isinstance(ended["code"], str) and isinstance(ended["message"], str))
        _parse(ended["at"])
    options, plan = want["options"], want["plan"]
    if options is None and plan is None:  # a stop on a home without a request
        return _need(want["wanted"] == "stopped")
    _need(set(options) == set(OPTIONS) and set(plan) == _PLAN)
    value, count, poll = (options[name] for name in OPTIONS[2:])
    _need(type(value) in (int, float) and math.isfinite(value) and value > 0)
    _need(type(count) is int and count >= 1)
    _need(type(poll) in (int, float) and 0 < poll <= 3600)
    _need(all(isinstance(plan[name], str) for name in ("dataset", "evidence", "alpha")))
    _need(all(isinstance(plan[name], dict) for name in ("params", "risk")))
    maybe = (options["alpha"], options["dataset"], plan["strategy"], plan["profile"])
    _need(all(text is None or isinstance(text, str) for text in maybe))
    # Exactly one of the two decides.
    _need(bool(plan["dataset"]) and bool(plan["alpha"]) != bool(plan["strategy"]))


def _need(ok: bool) -> None:
    if not ok:
        raise ValueError("a value is missing or not allowed")
