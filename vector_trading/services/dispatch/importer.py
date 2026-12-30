"""Result bundles: what a worker hands back, and how the main takes it in (DIST-04).

A bundle is an uncompressed tar file with a ``manifest.json`` and either:

- ``run.json``: the rows of one run of the worker's store (``runs``, ``run_series``,
  ``run_steps``, ``run_artifacts`` and its ``alpha_sources`` row), byte values as base64; or
- ``run.json`` with 1 to :data:`MAX_RUNS` runs (manifest kind ``runs``, UX11-27: the matrix of an
  alpha's setup), whose manifest lists each run with the SHA-256 of its rows; or
- ``dataset/<file>`` and ``dataset/meta.json``: a downloaded dataset and its sidecar; or
- ``command.json``: the outcome of a bot's command (manifest kind ``command``, FINAL-09): its
  ``status``, ``exit_code``, ``error``, ``log``, ``cut`` and ``duration_ms``.

The worker makes it in the job's own process from the store that process already holds, so no
second process opens a store with a running run. The main checks the SHA-256 and size of the whole
file the worker announced, then reads only the members it expects (regular files, known names,
bounded sizes) and writes them into its own store or data folder. It never opens the worker's store.
A run already in the main's store with the same rows is not imported twice, and a bundle of N
runs is imported whole or not at all: each run's rows must match the hash its manifest lists and
each alpha source its own hashes, in one transaction.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tarfile
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

FORMAT = 1
RUN_TABLES = ("run_series", "run_steps", "run_artifacts")
MAX_RUN_JSON_BYTES = 1 << 30
#: The most runs one bundle holds: the trials of a setup's matrix (``alpha_setup.HARD_CAP``).
MAX_RUNS = 5000
#: A manifest lists each run of a bundle with its hash: about 110 bytes a run.
MAX_MANIFEST_BYTES = 1 << 20
#: ``command.json``: 1 MiB of output, at most six JSON characters a byte.
MAX_COMMAND_JSON_BYTES = 8 << 20
#: The error codes a command's outcome has; any other is read as the first.
COMMAND_ERRORS = ("SCHEDULE_FAILED", "SCHEDULE_TIMEOUT", "CANCELLED")


def _encode(value: Any) -> Any:
    if isinstance(value, bytes | bytearray | memoryview):
        return {"$b64": base64.b64encode(bytes(value)).decode("ascii")}
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, dict) and set(value) == {"$b64"}:
        return base64.b64decode(str(value["$b64"]), validate=True)
    return value


def _rows(conn: sqlite3.Connection, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
    cursor = conn.execute(sql, args)
    names = [d[0] for d in cursor.description]
    return [{n: _encode(v) for n, v in zip(names, row, strict=True)} for row in cursor.fetchall()]


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


def _manifest(kind: str, **fields: Any) -> bytes:
    return json.dumps({"format": FORMAT, "kind": kind, **fields}, sort_keys=True).encode()


# -- at the worker --------------------------------------------------------------------------------


def _by_run(tables: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, list[Any]]]:
    """Run id to its rows of each table of :data:`RUN_TABLES`."""
    out: dict[str, dict[str, list[Any]]] = {}
    for table, rows in tables.items():
        for row in rows:
            mine = out.setdefault(str(row.get("run_id")), {t: [] for t in RUN_TABLES})
            mine[table].append(row)
    return out


def _run_sha256(run: dict[str, Any], rows: dict[str, list[Any]] | None) -> str:
    """The SHA-256 of one run's rows as they travel (its ``runs`` row and its table rows)."""
    whole = {"runs": run, **(rows or {t: [] for t in RUN_TABLES})}
    text = json.dumps(whole, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _export(store: Any, run_ids: list[str]) -> dict[str, Any]:
    runs: list[dict[str, Any]] = []
    tables: dict[str, list[dict[str, Any]]] = {t: [] for t in RUN_TABLES}
    sources: dict[str, dict[str, Any]] = {}
    with store._tx() as conn:
        for run_id in run_ids:
            run = _rows(conn, "SELECT * FROM runs WHERE id = ?", (run_id,))
            if not run:
                raise ConfigError(f"run '{run_id}' is not in the worker's store")
            runs.append(run[0])
            for table in RUN_TABLES:
                sql = f"SELECT * FROM {table} WHERE run_id = ?"  # noqa: S608 - fixed names
                tables[table] += _rows(conn, sql, (run_id,))
            source_hash = run[0].get("source_hash")
            if source_hash and source_hash not in sources:
                for row in _rows(
                    conn, "SELECT * FROM alpha_sources WHERE source_hash = ?", (source_hash,)
                ):
                    row.pop("saved_by", None)  # who saved it on the worker is not the main's owner
                    sources[str(source_hash)] = row
    return {"runs": runs, **tables, "alpha_sources": [sources[k] for k in sorted(sources)]}


def export_run(store: Any, run_id: str, out: Path) -> None:
    """Write the bundle of run ``run_id`` of ``store`` (the job process's own store) to ``out``."""
    body = _export(store, [run_id])
    with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tar:
        _add(tar, "manifest.json", _manifest("run", run_id=run_id))
        _add(tar, "run.json", json.dumps(body).encode())


def export_runs(store: Any, run_ids: list[str], out: Path) -> None:
    """Write the bundle of the runs ``run_ids`` (1 to :data:`MAX_RUNS`, the job process's own
    store) to ``out``; its manifest lists each run with the SHA-256 of its rows."""
    ids = list(dict.fromkeys(run_ids))
    if not 1 <= len(ids) <= MAX_RUNS:
        raise ConfigError(f"a result bundle holds 1 to {MAX_RUNS} runs, not {len(ids)}")
    body = _export(store, ids)
    rows = _by_run({t: body[t] for t in RUN_TABLES})
    listed = [
        {"run_id": r["id"], "sha256": _run_sha256(r, rows.get(r["id"]))} for r in body["runs"]
    ]
    with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tar:
        _add(tar, "manifest.json", _manifest("runs", runs=listed))
        _add(tar, "run.json", json.dumps(body).encode())


def export_dataset(data_file: Path, sidecar: Path, out: Path) -> None:
    """Write the bundle of a downloaded dataset file and its sidecar to ``out``."""
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.is_file() else None
    with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tar:
        _add(tar, "manifest.json", _manifest("dataset", file=data_file.name))
        tar.add(str(data_file), arcname=f"dataset/{data_file.name}", recursive=False)
        _add(tar, "dataset/meta.json", json.dumps(meta).encode())


# -- at the main ----------------------------------------------------------------------------------


def _member(tar: tarfile.TarFile, name: str, limit: int) -> bytes:
    try:
        info = tar.getmember(name)
    except KeyError:
        raise ConfigError(f"the result bundle has no {name}") from None
    if not info.isfile() or info.size > limit:
        raise ConfigError(f"{name} of the result bundle is not a file of at most {limit} bytes")
    handle = tar.extractfile(info)
    if handle is None:
        raise ConfigError(f"{name} of the result bundle cannot be read")
    return handle.read()


def manifest(bundle: Path) -> dict[str, Any]:
    with tarfile.open(bundle, "r:") as tar:
        found = json.loads(_member(tar, "manifest.json", MAX_MANIFEST_BYTES))
    if not isinstance(found, dict) or found.get("format") != FORMAT:
        raise ConfigError("the result bundle has another format; update the older side")
    return found


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})")}


def _insert(conn: sqlite3.Connection, table: str, row: dict[str, Any], mode: str = "") -> None:
    known = _columns(conn, table)
    extra = set(row) - known
    if extra:
        raise ConfigError(
            f"the worker's {table} has columns this main lacks ({', '.join(sorted(extra))}); "
            "update the main"
        )
    names = sorted(row)
    marks = ", ".join("?" * len(names))
    sql = f"INSERT {mode} INTO {table} ({', '.join(names)}) VALUES ({marks})"  # noqa: S608 - checked names
    conn.execute(sql, [_decode(row[n]) for n in names])


def _listed(found: dict[str, Any], runs: list[dict[str, Any]]) -> dict[str, str] | None:
    """Run id to the SHA-256 the manifest lists (None: a one-run bundle that lists none)."""
    if found.get("kind") != "runs":
        if len(runs) != 1:
            raise ConfigError("the result bundle holds more runs than its manifest lists")
        return None
    listed = found.get("runs")
    if not isinstance(listed, list) or not all(isinstance(x, dict) for x in listed):
        raise ConfigError("the manifest of the result bundle lists no runs")
    hashes = {str(x.get("run_id")): str(x.get("sha256")) for x in listed}
    if len(hashes) != len(listed) or sorted(hashes) != sorted(str(r.get("id")) for r in runs):
        raise ConfigError("the runs of the result bundle are not the runs its manifest lists")
    return hashes


def _check_source(source: Any) -> None:
    """An alpha source row's two hashes are those of its own text."""
    from vector_trading.host import registry

    if not isinstance(source, dict):
        raise ConfigError("an alpha source of the result bundle is not a row")
    text = source.get("source")
    if not isinstance(text, str):
        raise ConfigError("an alpha source of the result bundle has no text")
    whole = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if source.get("sha256") != whole or source.get("source_hash") != registry.source_hash(text):
        raise ConfigError("an alpha source of the result bundle does not match its hash")


def _import_one(conn: sqlite3.Connection, run: dict[str, Any], body: dict[str, Any]) -> bool:
    """Write one run and its rows; False when the same run is already there."""
    run_id = str(run.get("id") or "")
    found = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if found is not None:
        same = {k: _encode(found[k]) for k in found.keys()} == run  # noqa: SIM118 - sqlite3.Row
        if not same:
            raise ConfigError(f"run {run_id} is already in the main's store with other rows")
        return False
    _insert(conn, "runs", run)
    for table in RUN_TABLES:
        for row in body.get(table) or []:
            if row.get("run_id") == run_id:
                _insert(conn, table, row)
    return True


def _alert(store: Any, run: dict[str, Any]) -> None:
    """The ``run_finished`` or ``run_failed`` alert of a run a worker ran, worded as if it had
    ended on the main (Spec 30 section 14.5). It never raises into the import."""
    from vector_trading.services import alerts

    try:
        metrics = json.loads(run.get("metrics_json") or "null")
    except (TypeError, ValueError):
        metrics = None
    duration = run.get("duration_ms")
    alerts.run_ended(
        store._alerts,
        str(run["id"]),
        str(run.get("state")),
        run_kind=str(run.get("kind")),
        alpha=run.get("alpha") if isinstance(run.get("alpha"), str) else None,
        dataset=run.get("dataset") if isinstance(run.get("dataset"), str) else None,
        duration_ms=duration if isinstance(duration, int) and duration >= 0 else 0,
        metrics=metrics if isinstance(metrics, dict) else None,
        error=run.get("error") if isinstance(run.get("error"), str) else None,
    )


def import_run(store: Any, bundle: Path) -> dict[str, Any]:
    """Write the runs of ``bundle`` into the main's ``store``, all or none. A one-run bundle
    returns ``{run_id, imported}``; a bundle of the kind ``runs`` returns ``{runs: [{run_id,
    imported}], imported}`` (``imported``: any run was new). A run already there with the same
    rows is not written again. Once the runs are committed, each new one raises its alert, so a
    run imported again raises none."""
    found = manifest(bundle)
    with tarfile.open(bundle, "r:") as tar:
        body = json.loads(_member(tar, "run.json", MAX_RUN_JSON_BYTES))
    runs = body.get("runs") if isinstance(body, dict) else None
    if not isinstance(runs, list) or not runs or not all(isinstance(r, dict) for r in runs):
        raise ConfigError("the result bundle holds no run")
    if len(runs) > MAX_RUNS:
        raise ConfigError(f"the result bundle holds more than {MAX_RUNS} runs")
    hashes = _listed(found, runs)
    ids = {str(r.get("id") or "") for r in runs}
    tables = {t: list(body.get(t) or []) for t in RUN_TABLES}
    for table, rows in tables.items():
        if any(not isinstance(r, dict) or r.get("run_id") not in ids for r in rows):
            raise ConfigError(f"a {table} row of the bundle belongs to another run")
    if hashes is not None:
        grouped = _by_run(tables)
        for run in runs:
            if _run_sha256(run, grouped.get(str(run["id"]))) != hashes[str(run["id"])]:
                raise ConfigError(f"run {run['id']} of the result bundle does not match its hash")
    sources = body.get("alpha_sources") or []
    for source in sources:
        _check_source(source)
    done: list[dict[str, Any]] = []
    with store._tx() as conn:
        for source in sources:
            known = conn.execute(
                "SELECT sha256 FROM alpha_sources WHERE source_hash = ?", (source["source_hash"],)
            ).fetchone()
            if known is None:
                _insert(conn, "alpha_sources", {**source, "saved_by": None})
            elif known[0] != source["sha256"]:
                raise ConfigError("the run's alpha source clashes with another source of the main")
        for run in runs:
            done.append({"run_id": str(run["id"]), "imported": _import_one(conn, run, body)})
    for run, item in zip(runs, done, strict=True):
        if item["imported"]:
            _alert(store, run)
    if hashes is None:
        return done[0]
    return {"runs": done, "imported": any(x["imported"] for x in done)}


def read_command(bundle: Path, bot_id: str, command_id: str, run_id: str) -> dict[str, Any]:
    """The outcome of the command run the job was made for; a bundle of another bot, command or
    run is refused."""
    found = manifest(bundle)
    named = (found.get("kind"), found.get("bot_id"), found.get("command_id"), found.get("run_id"))
    if named != ("command", bot_id, command_id, run_id):
        raise ConfigError(f"the result bundle is not the one of run {run_id} of bot '{bot_id}'")
    with tarfile.open(bundle, "r:") as tar:
        body = json.loads(_member(tar, "command.json", MAX_COMMAND_JSON_BYTES))
    if not isinstance(body, dict):
        raise ConfigError("the result bundle holds no command outcome")
    status, exit_code, log = body.get("status"), body.get("exit_code"), body.get("log")
    duration, error = body.get("duration_ms"), body.get("error")
    error_ok = error is None or (
        isinstance(error, dict)
        and isinstance(error.get("code"), str)
        and isinstance(error.get("message"), str)
    )
    if (
        status not in ("ok", "failed", "timeout")
        or not (exit_code is None or type(exit_code) is int)
        or type(duration) is not int
        or not isinstance(log, str)
        or not error_ok
        or (status == "ok") != (error is None)
    ):
        raise ConfigError("the command outcome of the result bundle is malformed")
    return {
        "status": status,
        "exit_code": exit_code,
        "error": error
        and {
            "code": error["code"] if error["code"] in COMMAND_ERRORS else "SCHEDULE_FAILED",
            "message": error["message"][:500],
        },
        "log": log,
        "cut": body.get("cut") is True,
        "duration_ms": max(0, duration),
    }


def import_dataset(
    settings: Any, bundle: Path, dataset_id: str, expected: str | None
) -> dict[str, Any]:
    """Write the dataset of ``bundle`` into the main's data folder as ``dataset_id``.

    ``expected`` is the main's fingerprint of that dataset when the job was placed (None: it had
    none); a dataset the main changed meanwhile is not overwritten.
    """
    from vector_trading.services import data as data_service
    from vector_trading.services import data_fingerprint, dataset_meta

    if not data_service.ID_RE.fullmatch(dataset_id):
        raise ConfigError(f"'{dataset_id}' is not a dataset id")
    found = manifest(bundle)
    file_name = str(found.get("file") or "")
    suffix = Path(file_name).suffix
    if file_name != f"{dataset_id}{suffix}" or suffix not in data_fingerprint.SUFFIXES:
        raise ConfigError(f"the result bundle holds '{file_name}', not dataset '{dataset_id}'")
    folder = settings.data_dir
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / file_name
    staged = folder / f".{file_name}.import"
    with tarfile.open(bundle, "r:") as tar:
        info = tar.getmember(f"dataset/{file_name}")
        handle = tar.extractfile(info) if info.isfile() else None
        if handle is None:
            raise ConfigError("the dataset of the result bundle is not a file")
        with staged.open("wb") as out:
            shutil.copyfileobj(handle, out, 1 << 20)
        meta = json.loads(_member(tar, "dataset/meta.json", 1 << 24))
    with data_service.locked(target):
        now = data_fingerprint.dataset_file(settings, dataset_id)
        current = data_fingerprint.fingerprint(now) if now is not None else None
        if current != expected:
            staged.unlink()
            raise ConfigError(
                f"dataset '{dataset_id}' changed on the main while the worker downloaded it; "
                "its result was not imported"
            )
        if now is not None and now != target:
            now.unlink()
        os.replace(staged, target)
        sidecar = dataset_meta.sidecar_path(target)
        if isinstance(meta, dict):
            status = target.stat()
            if "schema" in meta:
                meta.update(
                    file_size=status.st_size,
                    file_mtime_ns=str(status.st_mtime_ns),
                    fingerprint=data_service.fingerprint_file(target),
                )
            sidecar.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
        elif sidecar.exists():
            sidecar.unlink()
    return data_fingerprint.describe(dataset_id, target)


__all__ = [
    "MAX_RUNS",
    "export_dataset",
    "export_run",
    "export_runs",
    "import_dataset",
    "import_run",
    "manifest",
    "read_command",
]
