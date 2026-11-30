"""One limited step of an evaluation: a check or a backtest of one revision (Spec 29 section 9.6).

A step runs as its own ``vth alphas eval-step`` process in its own home. It reads
``eval-step.json`` from that home, sets its limits before any alpha module loads, runs, and
writes ``eval-step.result.json``. The limits bound time, memory, CPU and priority; they are not
a sandbox: the alpha still runs as the person.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vector_trading.services.alpha_eval.snapshot import MAX_ALPHAS_PER_TURN
from vector_trading.services.alpha_eval.store import (
    LOCK_WAIT_SECONDS,
    STALE_SECONDS,
    TURN_SECONDS,
)
from vector_trading.services.bots.atomic import atomic_write

__all__ = [
    "BACKTEST_SECONDS",
    "CHECK_SECONDS",
    "CPU_GRACE_SECONDS",
    "DATA_LIMIT_MIB",
    "LOCK_WAIT_SECONDS",
    "MAX_ALPHAS_PER_TURN",
    "NICE",
    "RESULT_LIMIT_BYTES",
    "STALE_SECONDS",
    "STEP_FILE",
    "RESULT_FILE",
    "THREADS",
    "TURN_SECONDS",
    "apply_limits",
    "run_step",
]

CHECK_SECONDS = 60
BACKTEST_SECONDS = 120
DATA_LIMIT_MIB = 2048
CPU_GRACE_SECONDS = 5
NICE = 10
THREADS = 2
RESULT_LIMIT_BYTES = 1024 * 1024
MESSAGE_LIMIT = 500

STEP_FILE = "eval-step.json"
RESULT_FILE = "eval-step.result.json"
KINDS = ("check", "backtest")
_DROPPED = ("source", "unsafe_imports", "combine")
_CHECK_KEYS = ("ok", "causal", "prefix_status", "lookback_status", "message")
_METRIC_KEYS = ("sharpe_ratio", "cagr", "max_drawdown", "win_rate", "turnover")


def _error(code: str, message: str) -> dict[str, Any]:
    return {"code": code, "message": message[:MESSAGE_LIMIT]}


def apply_limits(seconds: int, data_limit_mib: int = DATA_LIMIT_MIB) -> dict[str, Any] | None:
    """Set this process's limits; return ``None``, or ``{code: "LIMITS", message}`` when one
    cannot be set. On Linux ``RLIMIT_DATA``; on POSIX ``RLIMIT_CPU`` (soft ``seconds`` +
    :data:`CPU_GRACE_SECONDS`, hard one more) and ``os.nice``. No value goes above the current
    hard limit. Windows gets none of these: its steps have the supervisor's time limit only."""
    if os.name != "posix":
        return None
    import resource

    try:
        if sys.platform.startswith("linux"):
            _lower(resource, resource.RLIMIT_DATA, data_limit_mib * 1024 * 1024, 0)
        soft = int(seconds) + CPU_GRACE_SECONDS
        _lower(resource, resource.RLIMIT_CPU, soft, 1)
        os.nice(NICE)
    except (OSError, ValueError) as exc:
        return _error("LIMITS", f"a limit could not be set: {exc}")
    return None


def _lower(resource: Any, which: int, soft: int, extra: int) -> None:
    """Set ``which`` to ``soft`` (hard ``soft + extra``), never above the current hard limit."""
    _cur_soft, cur_hard = resource.getrlimit(which)
    hard = soft + extra
    if cur_hard != resource.RLIM_INFINITY:
        hard = min(hard, cur_hard)
        soft = min(soft, hard)
    resource.setrlimit(which, (soft, hard))
    if resource.getrlimit(which)[0] > soft:
        raise OSError(f"limit {which} did not take")


def _read_step(home: Path) -> dict[str, Any] | None:
    path = home / STEP_FILE
    if not path.is_file():
        return None
    doc = json.loads(path.read_text("utf-8"))
    if not isinstance(doc, dict) or doc.get("kind") not in KINDS:
        raise ValueError(f"{STEP_FILE} is not a step")
    if not isinstance(doc.get("request"), dict):
        raise ValueError(f"{STEP_FILE} has no request")
    return doc


def _bounded(value: Any, ceiling: int) -> int:
    """A limit from the step file, never above the constant (the file can only lower it)."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= ceiling:
        return value
    return ceiling


def _subset(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    if kind == "check":
        return {k: data.get(k) for k in _CHECK_KEYS}
    metrics = data.get("metrics") or {}
    return {k: metrics.get(k) for k in _METRIC_KEYS}


def run_step(
    settings: Any, code_of: Callable[[BaseException], str] = lambda e: "INTERNAL"
) -> dict[str, Any]:
    """Run the step of ``<settings.home>/eval-step.json``; ``{ran: False}`` without it.

    It drops ``source``, ``unsafe_imports`` and ``combine`` from the request, applies the limits,
    and only then loads the engine and the alpha: ``check_alpha``, or ``run_backtest`` with a
    store on this home's ``VT_DB_PATH``. The result is written to ``eval-step.result.json``.
    """
    home = Path(settings.home)
    try:
        doc = _read_step(home)
    except (OSError, ValueError) as exc:
        return _finish(home, {"kind": None, "error": _error("STEP_FILE", str(exc))})
    if doc is None:
        return {"ran": False}
    kind = str(doc["kind"])
    request = {k: v for k, v in doc["request"].items() if k not in _DROPPED}
    ceiling = CHECK_SECONDS if kind == "check" else BACKTEST_SECONDS
    seconds = _bounded(doc.get("seconds"), ceiling)
    data_mib = _bounded(doc.get("data_limit_mib"), DATA_LIMIT_MIB)
    refused = apply_limits(seconds, data_mib)
    if refused is not None:
        return _finish(home, {"kind": kind, "error": refused})
    try:
        if kind == "check":
            from vector_trading.services.check import check_alpha

            data = check_alpha(settings, request)
        else:
            from vector_trading.services.backtest import run_backtest
            from vector_trading.services.store import Store

            data = run_backtest(settings, Store(settings.db_path), request)
    except MemoryError:
        return _finish(home, {"kind": kind, "error": _error("MEMORY", "MemoryError")})
    except Exception as exc:
        return _finish(home, {"kind": kind, "error": _error(code_of(exc), str(exc))})
    return _finish(home, {"kind": kind, "result": _subset(kind, data)})


def _finish(home: Path, body: dict[str, Any]) -> dict[str, Any]:
    out = {"ran": True, **body}
    atomic_write(home / RESULT_FILE, json.dumps(out, sort_keys=True, default=str).encode())
    return out
