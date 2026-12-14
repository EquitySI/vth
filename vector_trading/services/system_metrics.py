"""The figures of this machine and of the vth server process, for the local-data plugins.

``sample`` answers a ``SystemSample`` (Spec 41 section 8.6): CPU, memory, disks, the network totals
and the vth process. It writes nothing but the counters it keeps between two calls, and it answers
only these figures:

* the network is the totals of all interfaces, so no address and no connection is read;
* the disks are real filesystems (no ``/proc``, ``/sys``, ``tmpfs`` or snap loop);
* ``process`` is the process this server runs in: no other process, no command line, no environment.

``psutil`` is loaded on the first call. A build that cannot import it (a frozen bundle) raises
``Unavailable``, and the route answers ``UNAVAILABLE``.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Final

# A plain import, not a load by name: PyInstaller finds modules by reading imports, so the desktop
# bundle carries psutil only because of this line.
try:
    import psutil as _psutil_module  # type: ignore[import-untyped, unused-ignore]
except ImportError:  # a build that cannot import it answers UNAVAILABLE
    _psutil_module = None  # type: ignore[assignment, unused-ignore]

__all__ = ["METRICS", "Invalid", "Sampler", "Unavailable", "available", "sample"]

#: The five metrics of ``SystemSample``, in the order of the spec.
METRICS: Final = ("cpu", "memory", "disk", "network", "process")

#: Filesystem types that are not storage a person thinks of as a disk.
_VIRTUAL_FS: Final = frozenset(
    {
        "autofs",
        "binfmt_misc",
        "bpf",
        "cgroup",
        "cgroup2",
        "configfs",
        "debugfs",
        "devpts",
        "devtmpfs",
        "efivarfs",
        "fusectl",
        "hugetlbfs",
        "mqueue",
        "nsfs",
        "overlay",
        "proc",
        "pstore",
        "ramfs",
        "securityfs",
        "squashfs",
        "sysfs",
        "tmpfs",
        "tracefs",
    }
)
#: Mounts of the system itself, never a disk of the person.
_VIRTUAL_MOUNTS: Final = ("/proc", "/sys", "/dev", "/run", "/snap", "/var/lib/snapd")
#: A rate over less than this is the last rate again: two close calls would give a noisy figure.
_MIN_RATE_SECONDS: Final = 0.5
_FIRST_CPU_SECONDS: Final = 0.1
#: After this long without a call, a figure that is a mean since the last call would be a mean of
#: a long idle time: the counters start again and the call waits a moment for a fresh one.
_STALE_SECONDS: Final = 60.0


class Unavailable(RuntimeError):
    """This build cannot sample (``psutil`` is not importable)."""


class Invalid(ValueError):
    """A request for a metric that does not exist."""


def _load() -> Any:
    if _psutil_module is None:
        raise Unavailable("the system sampler is not in this build (psutil cannot be imported)")
    return _psutil_module


def available() -> bool:
    """Whether this build can sample."""
    try:
        _load()
    except Unavailable:
        return False
    return True


def _round(value: float, digits: int = 1) -> float:
    return round(float(value), digits)


def _is_real(fs: str, mount: str) -> bool:
    if fs.lower() in _VIRTUAL_FS:
        return False
    return not any(mount == base or mount.startswith(base + "/") for base in _VIRTUAL_MOUNTS)


class Sampler:
    """Takes a ``SystemSample`` and keeps the counters a rate needs between two calls.

    ``load``, ``clock``, ``now``, ``pid`` and ``sleep`` are seams: a test gives a fake ``psutil``, a
    fixed time and a fake process. The first call waits a fraction of a second, so that CPU and
    network have a figure.
    """

    def __init__(
        self,
        load: Callable[[], Any] = _load,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
        pid: int | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._load = load
        self._sleep = sleep
        self._clock = clock
        self._now = now or (lambda: datetime.now(UTC))
        self._pid = os.getpid() if pid is None else pid
        self._lock = threading.Lock()
        self._psutil: Any = None
        self._proc: Any = None
        self._net: tuple[float, int, int] | None = None
        self._net_rate: tuple[float, float] | None = None
        self._cpu_primed = False
        self._proc_primed = False
        self._last: float | None = None

    def _module(self) -> Any:
        if self._psutil is None:
            module = self._load()
            self._psutil = module
            self._proc = module.Process(self._pid)
            counters = module.net_io_counters()
            if counters is not None:
                self._net = (self._clock(), int(counters.bytes_recv), int(counters.bytes_sent))
        return self._psutil

    def sample(self, metrics: Sequence[str] | None = None) -> dict[str, Any]:
        wanted = tuple(METRICS) if metrics is None else tuple(metrics)
        unknown = [name for name in wanted if name not in METRICS]
        if not wanted or unknown:
            raise Invalid(f"metrics is a non-empty subset of {', '.join(METRICS)}")
        with self._lock:
            module = self._module()
            now = self._clock()
            if self._last is not None and now - self._last > _STALE_SECONDS:
                self._cpu_primed = self._proc_primed = False
                self._net = self._net_rate = None
            self._last = now
            body: dict[str, Any] = {"at": self._now().isoformat().replace("+00:00", "Z")}
            readers = {
                "cpu": self._cpu,
                "memory": self._memory,
                "disk": self._disk,
                "network": self._network,
                "process": self._own_process,
            }
            for name in METRICS:
                if name in wanted:
                    body[name] = readers[name](module)
            return body

    def _cpu(self, module: Any) -> dict[str, Any]:
        if not self._cpu_primed:
            module.cpu_percent(interval=None, percpu=True)
            self._sleep(_FIRST_CPU_SECONDS)
            self._cpu_primed = True
        cores = [_round(value) for value in module.cpu_percent(interval=None, percpu=True)]
        percent = _round(sum(cores) / len(cores)) if cores else 0.0
        return {"percent": percent, "cores": cores}

    def _memory(self, module: Any) -> dict[str, Any]:
        ram = module.virtual_memory()
        swap = module.swap_memory()
        return {
            "used": int(ram.used),
            "total": int(ram.total),
            "percent": _round(ram.percent),
            "swap_used": int(swap.used),
            "swap_total": int(swap.total),
        }

    def _disk(self, module: Any) -> list[dict[str, Any]]:
        rows: dict[str, dict[str, Any]] = {}
        for part in module.disk_partitions(all=False):
            if not _is_real(str(part.fstype), str(part.mountpoint)):
                continue
            try:
                usage = module.disk_usage(part.mountpoint)
            except OSError:
                continue
            if int(usage.total) <= 0:
                continue
            row: dict[str, Any] = {
                "mount": str(part.mountpoint),
                "fs": str(part.fstype),
                "used": int(usage.used),
                "total": int(usage.total),
            }
            # A bind mount shows the same device twice: the shortest mount point stands for it.
            key = str(part.device)
            if key not in rows or len(row["mount"]) < len(rows[key]["mount"]):
                rows[key] = row
        return sorted(rows.values(), key=lambda row: row["mount"])

    def _network(self, module: Any) -> dict[str, Any]:
        counters = module.net_io_counters()
        if counters is None:
            return {"rx_bytes_per_s": 0.0, "tx_bytes_per_s": 0.0}  # no interface: nothing moves
        if self._net is None:
            self._net = (self._clock(), int(counters.bytes_recv), int(counters.bytes_sent))
            self._net_rate = None
        if self._net_rate is None and self._clock() - self._net[0] < _MIN_RATE_SECONDS:
            self._sleep(_MIN_RATE_SECONDS - (self._clock() - self._net[0]))
            counters = module.net_io_counters()
        now = self._clock()
        received, sent = int(counters.bytes_recv), int(counters.bytes_sent)
        before, rx0, tx0 = self._net
        span = now - before
        if span >= _MIN_RATE_SECONDS:
            # A counter that went down (an interface was reset) is a rate of 0, not a negative one.
            self._net_rate = (max(0, received - rx0) / span, max(0, sent - tx0) / span)
            self._net = (now, received, sent)
        rx, tx = self._net_rate or (0.0, 0.0)
        return {"rx_bytes_per_s": _round(rx), "tx_bytes_per_s": _round(tx)}

    def _own_process(self, module: Any) -> dict[str, Any]:
        process = self._proc
        if not self._proc_primed:
            process.cpu_percent(None)  # the first call only starts the count
            self._sleep(_FIRST_CPU_SECONDS)
            self._proc_primed = True
        with process.oneshot():
            return {
                "pid": int(process.pid),
                "cpu_percent": _round(process.cpu_percent(None)),
                "rss": int(process.memory_info().rss),
                "threads": int(process.num_threads()),
                "uptime_s": max(0, int(time.time() - float(process.create_time()))),
            }


_shared = Sampler()


def sample(metrics: Sequence[str] | None = None) -> dict[str, Any]:
    """One ``SystemSample`` of the machine this server runs on."""
    return _shared.sample(metrics)
