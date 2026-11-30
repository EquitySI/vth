"""The resource limits of a look-ahead check child (Spec 06 section 3.7).

A process that runs the check under a CPU time or data limit (an evaluation step sets both)
passes what is left of each to its children, so the process and its children together stay
within the limits it was given: one child at a time, and each child lowers its own limits to
what is left before any alpha code loads. A process without such a limit passes nothing.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Any

#: The most children that run at once.
MAX_CHILDREN = 4
#: CPU seconds kept back for the parent's own work after its last child.
CPU_RESERVE = 1


def max_children(environ: Mapping[str, str] | None = None) -> int:
    """Children at once: at most :data:`MAX_CHILDREN`, the CPUs and ``VT_MAX_JOBS`` (a value
    that is not a positive integer counts as 1); 1 when this process has a CPU or data limit."""
    env = os.environ if environ is None else environ
    try:
        jobs = int(env.get("VT_MAX_JOBS", str(MAX_CHILDREN)))
    except ValueError:
        jobs = 1
    if limits_left():
        return 1
    return max(1, min(MAX_CHILDREN, os.cpu_count() or 1, jobs))


def limits_left() -> dict[str, int]:
    """What this process may give one child: ``cpu`` (seconds) when it has a CPU time limit,
    ``data`` (bytes) when it has a data limit. Empty without either (and on Windows)."""
    if sys.platform == "win32":
        return {}
    import resource

    left: dict[str, int] = {}
    cpu = resource.getrlimit(resource.RLIMIT_CPU)[0]
    if cpu != resource.RLIM_INFINITY:
        own = resource.getrusage(resource.RUSAGE_SELF)
        done = resource.getrusage(resource.RUSAGE_CHILDREN)
        used = own.ru_utime + own.ru_stime + done.ru_utime + done.ru_stime
        left["cpu"] = int(cpu - used) - CPU_RESERVE
    data = resource.getrlimit(resource.RLIMIT_DATA)[0]
    if data != resource.RLIM_INFINITY:
        left["data"] = data - _data_in_use(data)
    return left


def _data_in_use(limit: int) -> int:
    """Bytes of this process that count against its data limit: ``VmData`` on Linux, the peak
    resident size elsewhere; the whole ``limit`` when neither can be read."""
    if sys.platform == "win32":
        return limit
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/status", encoding="ascii") as status:
                for line in status:
                    if line.startswith("VmData:"):
                        return int(line.split()[1]) * 1024
            return limit
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak) if sys.platform == "darwin" else int(peak) * 1024
    except (OSError, ValueError, IndexError):
        return limit


def apply(limits: Mapping[str, Any]) -> None:
    """Lower this process's limits to ``limits`` (from :func:`limits_left` of the parent), the
    hard limits too, so they cannot be raised again. Raises when a limit cannot be set or
    leaves nothing to run with. Nothing to do for an empty ``limits``."""
    if not limits or sys.platform == "win32":
        return
    import resource

    cpu = limits.get("cpu")
    if cpu is not None:
        _lower(resource, resource.RLIMIT_CPU, int(cpu) - 1, int(cpu), "CPU time")
    data = limits.get("data")
    if data is not None:
        _lower(resource, resource.RLIMIT_DATA, int(data), int(data), "data")


def _lower(resource: Any, which: int, soft: int, hard: int, name: str) -> None:
    infinity = resource.RLIM_INFINITY
    now_soft, now_hard = resource.getrlimit(which)
    if now_hard != infinity:
        hard = min(hard, now_hard)
    if now_soft != infinity:
        soft = min(soft, now_soft)
    soft = min(soft, hard)
    if soft < 1:
        raise OSError(f"no {name} is left for the look-ahead check")
    resource.setrlimit(which, (soft, hard))
    got_soft, got_hard = resource.getrlimit(which)
    if infinity in (got_soft, got_hard) or got_soft > soft or got_hard > hard:
        raise OSError(f"the {name} limit of the look-ahead check did not take")
