"""The turn hook of ``chat send``: snapshot the alphas before the turn, record the changes after
it and start the supervisor (Spec 29 sections 9.3 and 9.5).

Nothing here raises into the turn: an error is one warning and no evaluation.
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vector_trading.services.alpha_eval import snapshot as snap
from vector_trading.services.alpha_eval.runner import turn_dir, vth_argv
from vector_trading.services.alpha_eval.store import EvalStore, NewRecord, enabled
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.chat.harnesses import get_db_path

__all__ = ["Watch", "finish", "watch"]

_log = logging.getLogger(__name__)

FATHER = "father"
BOT_SCOPE = "bot scope: this bot may not run backtest or check"
FROM_PHONE = "started from the phone"
NOT_STARTED = "could not start the evaluation"
#: How the supervisor is started; tests replace it.
SPAWN: Callable[..., Any] = subprocess.Popen
#: Removed from the supervisor's environment, as ``schedule_runner._REMOVED_ENV``.
REMOVED_ENV = ("VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN", "VT_CANCEL_FILE")


@dataclass(frozen=True)
class Watch:
    """What :func:`watch` saw before the turn."""

    settings: Any
    before: snap.Snapshot | None
    bot: str | None
    origin: str
    caller: str | None
    schedule_id: str | None
    reason: str | None


def _reason(bot: str | None, origin: str, caller: str | None) -> str | None:
    """The first rule of Spec 29 section 9.3 (2 to 4) the turn fails, else ``None``."""
    if bot is not None and bot != FATHER:
        return BOT_SCOPE
    if origin not in ("local", "schedule"):
        return FROM_PHONE
    if caller and caller != FATHER:
        return f"started by bot '{caller}'"
    return None


def watch(
    settings: Any,
    *,
    bot: str | None,
    origin: str,
    caller: str | None,
    schedule_id: str | None,
) -> Watch | None:
    """``None`` when the switch is off; else the snapshot before the turn and the reason the
    turn does not qualify, if any."""
    try:
        if not enabled(Path(settings.home)):
            return None
        before = snap.snapshot(Path(settings.alphas_dir))
        reason = _reason(bot, origin, caller or None)
        return Watch(settings, before, bot, origin, caller or None, schedule_id, reason)
    except Exception as exc:
        _log.warning("alpha evaluation: no snapshot before the turn: %s", exc)
        return None


def _plans(w: Watch) -> tuple[list[snap.RecordPlan], list[snap.Change]]:
    after = snap.snapshot(Path(w.settings.alphas_dir))
    if w.before is None or after is None:
        over = snap.RecordPlan("*", "*", "changed", None, None, "skipped", snap.OVER_BOUNDS, False)
        return [over], []
    found = snap.changes(w.before, after)
    return snap.plan_records(found), found


def _write_texts(folder: Path, found: list[snap.Change], files: set[str]) -> None:
    for side in ("before", "after"):
        (folder / side).mkdir(mode=0o700, parents=True, exist_ok=True)
    for ch in found:
        if ch.file not in files:
            continue
        if ch.before_text is not None:
            atomic_write(folder / "before" / ch.file, ch.before_text.encode("utf-8"))
        if ch.after_text is not None:
            atomic_write(folder / "after" / ch.file, ch.after_text.encode("utf-8"))


def _supervisor_env(settings: Any) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in REMOVED_ENV}
    env.update(
        {
            "VT_HOME": str(Path(settings.home).resolve()),
            "VT_DATA_DIR": str(Path(settings.data_dir).resolve()),
            "VT_ALPHAS_DIR": str(Path(settings.alphas_dir).resolve()),
            "VT_PROFILES_DIR": str(Path(settings.profiles_dir).resolve()),
            "VT_DB_PATH": str(Path(settings.db_path).resolve()),
        }
    )
    return env


def _start(settings: Any, turn_id: str, spawn: Callable[..., Any], reap: bool) -> None:
    options: dict[str, Any] = {
        "cwd": str(Path(settings.home).resolve()),
        "env": _supervisor_env(settings),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "posix":
        options["start_new_session"] = True
    else:
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        options["creationflags"] = flags | getattr(subprocess, "DETACHED_PROCESS", 0)
    child = spawn([*vth_argv(), "alphas", "eval-run", turn_id], **options)
    if reap and hasattr(child, "wait"):
        threading.Thread(target=child.wait, name=f"eval-run-{turn_id}", daemon=True).start()


def finish(
    w: Watch | None,
    *,
    session_id: str,
    message_id: str | None,
    spawn: Callable[..., Any] | None = None,
    reap: bool = False,
) -> dict[str, Any] | None:
    """Record the turn's changes and start the supervisor; return the summary, or ``None``
    when there is no watch or nothing changed. ``reap`` (inside the server) waits on the
    supervisor in a daemon thread. It never raises."""
    if w is None:
        return None
    try:
        return _finish(w, session_id, message_id, spawn or SPAWN, reap)
    except Exception as exc:
        _log.warning("alpha evaluation: the turn was not recorded: %s", exc)
        return None


def _finish(
    w: Watch, session_id: str, message_id: str | None, spawn: Callable[..., Any], reap: bool
) -> dict[str, Any] | None:
    plans, found = _plans(w)
    if not plans:
        return None
    records = []
    for p in plans:
        state, reason = p.state, p.reason
        if w.reason is not None and state == "queued":
            state, reason = "skipped", w.reason
        records.append(
            NewRecord(p.file, p.alpha, p.change, p.before_hash, p.after_hash, state, reason)
        )
    home = Path(w.settings.home)
    store = EvalStore(get_db_path(home))
    turn_id = uuid.uuid4().hex
    store.add_turn(
        records,
        session_id=session_id,
        message_id=message_id,
        bot_id=w.bot,
        schedule_id=w.schedule_id,
        origin=w.origin,
        turn_id=turn_id,
    )
    queued = {r.file for r in records if r.state == "queued"}
    if queued:
        try:
            _write_texts(turn_dir(home, turn_id), found, queued)
            _start(w.settings, turn_id, spawn, reap)
        except Exception as exc:
            _log.warning("alpha evaluation: the supervisor did not start: %s", exc)
            for row in store.turn_rows(turn_id):
                if row["state"] == "queued":
                    with contextlib.suppress(Exception):
                        store.move(row["id"], "failed", reason=NOT_STARTED)
    rows = store.turn_rows(turn_id)
    states = {r["state"] for r in rows}
    state = next((s for s in ("queued", "skipped", "failed") if s in states), "failed")
    alphas = [
        {"alpha": r["alpha"], "file": r["file"], "state": r["state"], "reason": r["reason"]}
        for r in rows
    ]
    return {"turn_id": turn_id, "state": state, "alphas": alphas}
