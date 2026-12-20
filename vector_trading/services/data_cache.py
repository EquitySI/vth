"""The data cache of this process and the status files of the others (Spec 27 section 12).

The cache itself is Rust (``vt-io``): this module holds the one instance of the process, gives
it the budget in force and writes ``data/.cache/<pid>.json`` so that ``data cache status`` can
list every live process. The files hold numbers about the cache and are never sent anywhere.
"""

from __future__ import annotations

import atexit
import json
import logging
import math
import os
import struct
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.services import data_settings

MB = 1_000_000
KINDS = ("server", "worker", "cli", "paper")
STATUS_DIR = ".cache"
#: A status file is written at most once in this many seconds.
WRITE_EVERY_S = 1.0
#: A status file larger than this is not one of ours.
FILE_LIMIT = 1 << 20

_log = logging.getLogger(__name__)


def _stamp(ns: int) -> str:
    when = datetime.fromtimestamp(ns // 1_000_000_000, UTC)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


_STARTED = _stamp(time.time_ns())

_lock = threading.Lock()
_cache: _core.DataCache | None = None
#: The data folder whose ``.cache`` holds this process's status file.
_folder: Path | None = None

_write_lock = threading.Lock()
_written_at = -math.inf
_written_to: Path | None = None
_timer: threading.Timer | None = None


def estimate_bytes(rows: int, numeric_columns: int) -> int:
    """What a dataset needs in memory, before it is read: 8 bytes for the time and for each
    number of a row, and 64 for its symbol and its place in the index."""
    return rows * (8 * (1 + numeric_columns) + 64)


# -- the notice of a panel that does not fit -------------------------------------------------


def _log_notice(text: str) -> None:
    _log.warning(text)


_notice: Callable[[str], None] = _log_notice


def set_notice_sink(sink: Callable[[str], None]) -> None:
    """Where the notice of a dataset larger than the budget goes (a run's events)."""
    global _notice
    _notice = sink


def _too_large(file: os.PathLike[str], size: int, budget: int) -> None:
    _notice(
        f"{Path(file).stem} needs about {math.ceil(size / MB)} MB; the data cache holds "
        f"{budget // MB} MB. Raise the budget to keep it in memory."
    )


def _fingerprint(file: os.PathLike[str], trust_sidecar: bool) -> str:
    from vector_trading.services import data, dataset_meta

    path = Path(file)
    if trust_sidecar:
        meta = dataset_meta.current(path, path.stat())
        if meta is not None:
            return str(meta["fingerprint"])
    return data.fingerprint_file(path)


# -- the cache of this process ---------------------------------------------------------------


def _use(folder: Path) -> _core.DataCache:
    """This process's cache with the budget in force for the data folder ``folder``."""
    global _cache, _folder
    budget = data_settings.load(folder).cache_budget_mb * MB
    with _lock:
        if _cache is None:
            _cache = _core.DataCache(budget, _fingerprint, time.time_ns, _too_large)
        _folder = folder
        _cache.set_budget(budget)
        return _cache


def load(
    path: Path,
    symbols: list[str] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    interval: str | None = None,
) -> Any:
    """The dataset file as the caller's own Rust ``DataFrame``, from the cache when it is there;
    ``interval`` is its bar interval instead of the inferred one."""
    cache = _use(path.parent)
    try:
        return _core.load_dataset(str(path), symbols, start, end, interval, cache)
    finally:
        _changed()


def forget(path: Path) -> None:
    """Drop the entries of a dataset file this process has just written."""
    if _cache is not None:
        _cache.forget(str(path))
        _changed()


def clear() -> None:
    """Empty the cache of this process."""
    if _cache is not None:
        _cache.clear()
        flush()


def apply_settings(folder: Path) -> None:
    """Give the cache the budget in force at once: a lower one evicts until it fits."""
    if _cache is not None:
        _use(folder)
        flush()


def files() -> list[Path]:
    """The dataset files this process holds bars of."""
    if _cache is None:
        return []
    return sorted({Path(e["file"]) for e in _cache.status()["entries"]})


def holds(dataset_id: str) -> bool:
    """Whether this process holds bars of the dataset."""
    return any(path.stem == dataset_id for path in files())


# -- what the status shows -------------------------------------------------------------------


def _kind() -> str:
    words = [a for a in sys.argv[1:] if not a.startswith("-")]
    if words[:1] == ["worker"]:
        return "worker"
    if words[:2] == ["paper", "start"]:
        return "paper"
    if words[:1] in (["serve"], ["ui"]) or "vector_trading.server.app" in sys.modules:
        return "server"
    return "cli"


def _entry(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "dataset": Path(raw["file"]).stem,
        "fingerprint": raw["fingerprint"],
        "symbols": raw["symbols"],
        "rows": raw["rows"],
        "bytes": raw["bytes"],
        "first": _stamp(raw["first_ns"]),
        "last": _stamp(raw["last_ns"]),
        "hits": raw["hits"],
        "last_used": _stamp(raw["last_used_ns"]),
    }


_COUNTS = ("budget_bytes", "used_bytes", "hits", "misses", "evictions", "too_large", "load_ms")


def own_process(budget_bytes: int) -> dict[str, Any]:
    """This process's part of the status (``CacheProcess`` of Spec 27 section 12.7)."""
    held = _cache.status() if _cache is not None else None
    counts = {key: held[key] if held else 0 for key in _COUNTS}
    if held is None:
        counts["budget_bytes"] = budget_bytes
    return {
        "pid": os.getpid(),
        "kind": _kind(),
        "answering": True,
        "started": _STARTED,
        "updated": _stamp(time.time_ns()),
        **counts,
        "entries": [_entry(e) for e in held["entries"]] if held else [],
    }


# -- status files ----------------------------------------------------------------------------


def _changed() -> None:
    """Write the status file now, or once the second since the last write has passed. A home
    without the status folder has had no write, so it never waits."""
    global _timer
    with _write_lock:
        wait = _written_at + WRITE_EVERY_S - time.monotonic()
        if wait <= 0 or (_folder is not None and not (_folder / STATUS_DIR).is_dir()):
            _write()
        elif _timer is None:
            _timer = threading.Timer(wait, flush)
            _timer.daemon = True
            _timer.start()


def flush() -> None:
    """Write the status file now."""
    with _write_lock:
        _write()


def _remove(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        _log.debug("cannot remove %s: %s", path, exc)


def _write() -> None:
    """With ``_write_lock`` held: the file of a cache with entries, and none for an empty one."""
    global _written_at, _written_to, _timer
    if _timer is not None:
        _timer.cancel()
        _timer = None
    if _cache is None or _folder is None:
        return
    target = _folder / STATUS_DIR / f"{os.getpid()}.json"
    if _written_to != target:
        _remove(_written_to)
        _written_to = None
    status = own_process(0)
    if not status["entries"]:
        _remove(_written_to)
        _written_to = None
        return
    status["answering"] = False
    status["start"] = process_start(os.getpid())
    temp = target.with_name(f".{target.name}.tmp")
    try:
        target.parent.mkdir(exist_ok=True)
        temp.write_text(json.dumps(status))
        os.replace(temp, target)
    except OSError as exc:  # the status never fails a run
        _log.debug("cannot write %s: %s", target, exc)
        _remove(temp)
        return
    _written_at, _written_to = time.monotonic(), target


@atexit.register
def _at_exit() -> None:
    global _cache
    with _write_lock:
        _cache = None
        _remove(_written_to)


def _whole(value: Any) -> bool:
    return type(value) is int and value >= 0


_ENTRY_TEXT = ("dataset", "fingerprint", "first", "last", "last_used")
_ENTRY_COUNTS = ("symbols", "rows", "bytes", "hits")


def _checked_entry(raw: Any) -> dict[str, Any]:
    if not all(isinstance(raw[key], str) for key in _ENTRY_TEXT):
        raise ValueError("entry text")
    if not all(_whole(raw[key]) for key in _ENTRY_COUNTS):
        raise ValueError("entry counts")
    return {key: raw[key] for key in (*_ENTRY_TEXT, *_ENTRY_COUNTS)}


def _checked(raw: Any, pid: int) -> dict[str, Any]:
    """Another process's status with only the fields we know, or ``ValueError``."""
    if raw["pid"] != pid or raw["kind"] not in KINDS:
        raise ValueError("process")
    if not all(isinstance(raw[key], str) for key in ("started", "updated")):
        raise ValueError("times")
    if not all(_whole(raw[key]) for key in _COUNTS):
        raise ValueError("counts")
    return {
        "pid": pid,
        "kind": raw["kind"],
        "answering": False,
        "started": raw["started"],
        "updated": raw["updated"],
        **{key: raw[key] for key in _COUNTS},
        "entries": [_checked_entry(e) for e in raw["entries"]],
    }


def other_processes(folder: Path) -> list[dict[str, Any]]:
    """The live processes with a status file, by pid. The file of a process that is gone (no
    such pid, or one started at another time) is removed; a damaged file of a live one is
    left out."""
    found: list[tuple[int, dict[str, Any]]] = []
    for path in (folder / STATUS_DIR).glob("*.json"):
        if not path.stem.isdecimal() or len(path.stem) > 10:
            continue
        pid = int(path.stem)
        if pid == os.getpid():
            continue
        start = process_start(pid)
        try:
            if path.stat().st_size > FILE_LIMIT:
                raise ValueError("too large")
            raw = json.loads(path.read_bytes())
            recorded = raw.get("start") if isinstance(raw, dict) else None
        except (OSError, ValueError, RecursionError):
            raw, recorded = None, None
        if start is None or (recorded is not None and recorded != start):
            _remove(path)
            continue
        try:
            found.append((pid, _checked(raw, pid)))
        except (KeyError, TypeError, ValueError):
            continue
    return [status for _pid, status in sorted(found)]


def status(folder: Path) -> dict[str, Any]:
    """``vt.data.cache.status.v1``: this process first, then the other live ones."""
    current = data_settings.load(folder)
    apply_settings(folder)
    budget = current.cache_budget_mb * MB
    processes = [own_process(budget), *other_processes(folder)]
    return {
        "budget_bytes": budget,
        "budget_from": current.sources["cache_budget_mb"],
        "machine_bytes": machine_bytes(),
        "total_bytes": sum(p["used_bytes"] for p in processes),
        "processes": processes,
    }


# -- what the operating system knows ---------------------------------------------------------


def process_start(pid: int) -> str | None:
    """When the process ``pid`` started, in the system's own units, ``None`` when no such
    process runs, and ``""`` when it runs but the system does not say when it started."""
    if pid <= 0:
        return None
    if sys.platform == "win32":
        return _windows_start(pid)
    if sys.platform.startswith("linux"):
        try:
            text = Path(f"/proc/{pid}/stat").read_text(errors="replace")
        except FileNotFoundError:
            return None
        except OSError:
            return ""
        fields = text.rpartition(")")[2].split()  # from field 3, the state
        return None if fields[0] in ("Z", "X") else fields[19]
    try:
        os.kill(pid, 0)
    except PermissionError:
        pass
    except (OSError, OverflowError):
        return None
    return _darwin_start(pid) if sys.platform == "darwin" else ""


def _darwin_start(pid: int) -> str:
    import ctypes

    info = ctypes.create_string_buffer(136)  # struct proc_bsdinfo; the start time ends it
    try:
        read = ctypes.CDLL(None).proc_pidinfo(pid, 3, ctypes.c_uint64(0), info, len(info))
    except (OSError, AttributeError):
        return ""
    if read != len(info):
        return ""
    seconds, micros = struct.unpack_from("=QQ", info.raw, 120)
    return f"{seconds}.{micros:06}"


def _windows_start(pid: int) -> str | None:
    if sys.platform != "win32":  # for the type checker
        return None
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return "" if ctypes.get_last_error() == 5 else None  # 5: access denied, so it runs
    try:
        code = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        answered = kernel.GetExitCodeProcess(wintypes.HANDLE(handle), ctypes.byref(code))
        if answered and code.value != 259:  # STILL_ACTIVE
            return None
        if not kernel.GetProcessTimes(wintypes.HANDLE(handle), *map(ctypes.byref, times)):
            return ""
        return str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def machine_bytes() -> int | None:
    """The machine's memory as the operating system reports it, else ``None``."""
    if sys.platform == "win32":
        return _windows_memory()
    try:
        size = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None
    return size if size > 0 else None


def _windows_memory() -> int | None:
    if sys.platform != "win32":  # for the type checker
        return None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_uint32),
            ("load", ctypes.c_uint32),
            *((name, ctypes.c_uint64) for name in
              ("total", "free", "page_total", "page_free", "virtual_total", "virtual_free",
               "extended")),
        ]  # fmt: skip

    status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
    if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.total)
