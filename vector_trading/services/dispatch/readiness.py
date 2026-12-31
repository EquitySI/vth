"""Readiness of a worker: its datasets and plugins, and sending it a dataset (DIST-05).

``vth nodes ready`` at a worker lists every dataset with its fingerprint (``data_fingerprint``)
and every installed plugin package with its version. Before placing a job the main compares that
report with the job spec: a dataset the worker lacks, or has with another fingerprint, is sent
from the main over the paired link, unless it is over :data:`MAX_DATASET_BYTES`; a plugin the
worker lacks or has at another version refuses the worker, because plugins are installed by a
person at the worker's own console.

A sent dataset arrives in ``<home>/node/incoming/<sha256>.part`` in pieces of at most
:data:`CHUNK_BYTES`; a dropped link resumes at the bytes already there. The worker keeps it only
when its SHA-256 and size are the ones the main announced, then moves it into its data folder under
the dataset's writer lock.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch.command_spec import COMMAND_KIND

#: The largest dataset a main sends to a worker, and a worker takes.
MAX_DATASET_BYTES = 4 << 30
#: The largest piece of one call.
CHUNK_BYTES = 8 << 20
#: Set by ``vth serve --node --accept-commands`` for its own process.
COMMANDS_ENV = "VT_NODE_COMMANDS"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def installed_plugins() -> list[dict[str, str]]:
    """Every installed distribution that registers a vth plugin group, with its version."""
    from vector_trading.services.plugin_check import GROUP_KIND

    found: dict[str, dict[str, str]] = {}
    for dist in metadata.distributions():
        try:
            name = str(dist.metadata["Name"] or "")
            groups = {e.group for e in dist.entry_points}
        except (KeyError, OSError, ValueError):
            continue
        kinds = sorted(GROUP_KIND[g] for g in groups if g in GROUP_KIND)
        if name and kinds and name.lower() not in found:
            found[name.lower()] = {"name": name, "version": dist.version, "kind": kinds[0]}
    return [found[k] for k in sorted(found)]


def node_mode() -> bool:
    """True in the process of ``vth serve --node``: it runs dispatched jobs."""
    return os.environ.get("VT_NODE") == "1"


def accepts_commands() -> bool:
    """True in the process of ``vth serve --node --accept-commands``: this worker's owner lets its
    paired main run a bot's registered command here (FINAL-09)."""
    return node_mode() and os.environ.get(COMMANDS_ENV) == "1"


def accepts() -> list[str]:
    """The kinds of job this process runs for a paired main."""
    from vector_trading.services.dispatch.rules import DISPATCHABLE

    if not node_mode():
        return []
    return sorted(k for k in DISPATCHABLE if k != COMMAND_KIND or accepts_commands())


def report(settings: Any) -> dict[str, Any]:
    """The readiness part of ``nodes ready``: datasets, plugins and what this home runs. A plugin
    also says how a person reads it (``display``, ``display_name``, ``tier``, CCR-28-1); a job spec
    reuses ``installed_plugins`` and has none of these."""
    from vector_trading.services.plugin_list import shown_fields

    return {
        "datasets": data_fingerprint.datasets(settings),
        "plugins": [{**plugin, **shown_fields(plugin["name"])} for plugin in installed_plugins()],
        "accepts": accepts(),
        "max_dataset_bytes": MAX_DATASET_BYTES,
        "spool": spool(settings.home),
    }


def spool(home: Path) -> dict[str, Any]:
    """The bounded result spool of this home as a worker (DIST-08): the jobs it runs, the
    results that wait for their main, their bytes and the caps. Counts only: which main a result
    belongs to is not told to another."""
    from vector_trading.services.dispatch.node_server import SPOOL_BYTES, SPOOL_JOBS, TERMINAL

    running = waiting = size = kept = 0
    for path in sorted((home / "node" / "spool").glob("jb_*/state.json")):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        kept += 1
        if job.get("state") not in TERMINAL:
            running += 1
            continue
        result = path.parent / "result.tar"
        if job.get("state") == "succeeded" and result.is_file():
            waiting += 1
            size += result.stat().st_size
    return {
        "running": running,
        "waiting": waiting,
        "kept": kept,
        "bytes": size,
        "cap_bytes": SPOOL_BYTES,
        "cap_jobs": SPOOL_JOBS,
        "full": kept >= SPOOL_JOBS or size >= SPOOL_BYTES,
    }


def verdict(spec: dict[str, Any], ready: dict[str, Any] | None) -> dict[str, Any]:
    """Whether a worker with the ready report ``ready`` can take ``spec``, and why not.

    Returns ``{ok, send, reasons, missing_dataset, missing_plugin}``: ``send`` are the datasets the
    main sends before submitting. The last two name the first dataset (``sent``: the main sends it
    when the job starts; else it is over the limit) and the first plugin (``has``: the other version
    found there) the worker lacks, None when it lacks none.
    """
    lack: dict[str, Any] = {"missing_dataset": None, "missing_plugin": None}
    if not isinstance(ready, dict):
        return {"ok": False, "send": [], "reasons": ["the worker gave no ready report"], **lack}
    reasons = list(ready.get("reasons") or [])
    if spec["kind"] not in (ready.get("accepts") or []):
        flag = " --accept-commands" if spec["kind"] == COMMAND_KIND else ""
        reasons.append(
            f"the worker does not run {spec['kind']} jobs: start it with vth serve --node{flag}"
        )
    have = {d.get("id"): d for d in ready.get("datasets") or [] if isinstance(d, dict)}
    limit = min(MAX_DATASET_BYTES, int(ready.get("max_dataset_bytes") or MAX_DATASET_BYTES))
    send = []
    for wanted in spec.get("datasets") or []:
        found = have.get(wanted["id"])
        if found is not None and found.get("fingerprint") == wanted["fingerprint"]:
            continue
        size = int(wanted["size_bytes"])
        if lack["missing_dataset"] is None:
            lack["missing_dataset"] = {
                "id": wanted["id"],
                "fingerprint": wanted["fingerprint"],
                "size_bytes": size,
                "sent": size <= limit,
            }
        if size > limit:
            reasons.append(
                f"dataset {wanted['id']} is {size >> 20} MiB, over the "
                f"{limit >> 20} MiB a main sends; copy it to the worker by hand"
            )
            continue
        send.append(wanted)
    plugins = {
        str(p.get("name", "")).lower(): p for p in ready.get("plugins") or [] if isinstance(p, dict)
    }
    for needed in spec.get("plugins") or []:
        found = plugins.get(needed["name"].lower())
        has = None if found is None else str(found.get("version"))
        if has != needed["version"] and lack["missing_plugin"] is None:
            lack["missing_plugin"] = {
                "name": needed["name"],
                "version": needed["version"],
                "has": has,
            }
        if found is None:
            reasons.append(
                f"plugin {needed['name']} {needed['version']} is not installed on the worker; "
                "install it at the worker's console"
            )
        elif found.get("version") != needed["version"]:
            reasons.append(
                f"plugin {needed['name']} is {found.get('version')} on the worker and "
                f"{needed['version']} on the main; install {needed['version']} at the worker"
            )
    return {"ok": not reasons, "send": send if not reasons else [], "reasons": reasons, **lack}


# -- sending (at the main) ------------------------------------------------------------------------


def send_dataset(
    home: Path,
    node: dict[str, Any],
    settings: Any,
    item: dict[str, Any],
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Send one dataset of the main to a worker, resuming a transfer that was cut."""
    from vector_trading.services import dataset_meta
    from vector_trading.services.dispatch import client

    path = data_fingerprint.dataset_file(settings, item["id"])
    if path is None:
        raise ConfigError(f"dataset '{item['id']}' is not on the main")
    size = path.stat().st_size
    if size > MAX_DATASET_BYTES:
        raise ConfigError(f"dataset '{item['id']}' is over {MAX_DATASET_BYTES >> 20} MiB")
    sha = data_fingerprint.content_sha256(path)
    meta = dataset_meta.load_raw(dataset_meta.sidecar_path(path))
    query = {"sha256": sha, "size": size}
    with client.link(home, node) as open_link:
        offset = int(open_link.json("GET", f"/datasets/{item['id']}", params=query)["offset"])
        with path.open("rb") as handle:
            handle.seek(offset)
            while offset < size:
                piece = handle.read(CHUNK_BYTES)
                if not piece:
                    raise ConfigError(f"dataset '{item['id']}' changed while it was sent")
                answer = open_link.json(
                    "PUT",
                    f"/datasets/{item['id']}",
                    params={**query, "offset": offset},
                    content=piece,
                )
                offset = int(answer["offset"])
                if progress is not None:
                    progress(offset, size)
        body = {"sha256": sha, "size": size, "file": path.name, "meta": meta}
        return open_link.json("POST", f"/datasets/{item['id']}/commit", body=body)


# -- receiving (at the worker) --------------------------------------------------------------------


class Incoming:
    """The datasets a worker is being sent, under ``<home>/node/incoming``."""

    def __init__(self, home: Path, settings: Any, limit: int = MAX_DATASET_BYTES) -> None:
        self.folder = home / "node" / "incoming"
        self.settings = settings
        self.limit = limit

    def _part(self, sha: str, size: int) -> Path:
        if not SHA_RE.fullmatch(sha):
            raise ConfigError("sha256 is 64 hex digits")
        if not 0 <= size <= self.limit:
            raise ConfigError(f"a dataset sent to a worker is at most {self.limit >> 20} MiB")
        self.folder.mkdir(parents=True, exist_ok=True)
        return self.folder / f"{sha}.part"

    def offset(self, sha: str, size: int) -> int:
        part = self._part(sha, size)
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        return have

    def write(self, sha: str, size: int, offset: int, piece: bytes) -> int:
        part = self._part(sha, size)
        have = part.stat().st_size if part.exists() else 0
        if offset != have:
            raise ConfigError(f"the piece starts at {offset}, but {have} bytes are here")
        if have + len(piece) > size or len(piece) > CHUNK_BYTES:
            raise ConfigError("the piece goes past the announced size")
        with part.open("ab") as out:
            out.write(piece)
        return have + len(piece)

    def commit(
        self, dataset_id: str, sha: str, size: int, file_name: str, meta: Any
    ) -> dict[str, Any]:
        """Keep a complete dataset: check it, then move it into the data folder."""
        from vector_trading.services import data as data_service
        from vector_trading.services import dataset_meta

        if not data_service.ID_RE.fullmatch(dataset_id):
            raise ConfigError(f"'{dataset_id}' is not a dataset id")
        suffix = Path(file_name).suffix
        if file_name != f"{dataset_id}{suffix}" or suffix not in data_fingerprint.SUFFIXES:
            raise ConfigError(f"'{file_name}' is not the file of dataset '{dataset_id}'")
        part = self._part(sha, size)
        if not part.exists() or part.stat().st_size != size:
            raise ConfigError("the dataset has not been sent whole")
        if data_fingerprint.content_sha256(part) != sha:
            part.unlink()
            raise ConfigError("the dataset's SHA-256 does not match; it was removed, send it again")
        folder = self.settings.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / file_name
        with data_service.locked(target):
            for other in data_fingerprint.SUFFIXES:
                stale = folder / f"{dataset_id}{other}"
                if other != suffix and stale.exists():
                    stale.unlink()
            os.replace(part, target)
            sidecar = dataset_meta.sidecar_path(target)
            if isinstance(meta, dict):
                status = target.stat()
                kept = dict(meta)
                if "schema" in kept:
                    kept.update(
                        file_size=status.st_size,
                        file_mtime_ns=str(status.st_mtime_ns),
                        fingerprint=data_service.fingerprint_file(target),
                    )
                sidecar.write_text(json.dumps(kept, indent=2, sort_keys=True), encoding="utf-8")
            elif sidecar.exists():
                sidecar.unlink()
        return data_fingerprint.describe(dataset_id, target)


__all__ = [
    "CHUNK_BYTES",
    "COMMANDS_ENV",
    "MAX_DATASET_BYTES",
    "Incoming",
    "accepts",
    "accepts_commands",
    "installed_plugins",
    "node_mode",
    "report",
    "send_dataset",
    "verdict",
]
