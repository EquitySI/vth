"""Result bundles: what a worker hands back, and how the main takes it in (DIST-04).

A bundle is an uncompressed tar file with a ``manifest.json`` and either:

- ``run.json``: the rows of one run of the worker's store (``runs``, ``run_series``,
  ``run_steps``, ``run_artifacts`` and its ``alpha_sources`` row), byte values as base64; or
- ``dataset/<file>`` and ``dataset/meta.json``: a downloaded dataset and its sidecar.

The worker makes it in the job's own process from the store that process already holds, so no
second process opens a store with a running run. The main checks the SHA-256 and size of the whole
file the worker announced, then reads only the members it expects (regular files, known names,
bounded sizes) and writes them into its own store or data folder. It never opens the worker's store.
A run already in the main's store with the same rows is not imported twice.
"""

from __future__ import annotations

import base64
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


def export_run(store: Any, run_id: str, out: Path) -> None:
    """Write the bundle of run ``run_id`` of ``store`` (the job process's own store) to ``out``."""
    with store._tx() as conn:
        run = _rows(conn, "SELECT * FROM runs WHERE id = ?", (run_id,))
        if not run:
            raise ConfigError(f"run '{run_id}' is not in the worker's store")
        tables = {
            t: _rows(conn, f"SELECT * FROM {t} WHERE run_id = ?", (run_id,))  # noqa: S608 - fixed names
            for t in RUN_TABLES
        }
        source_hash = run[0].get("source_hash")
        sources = (
            _rows(conn, "SELECT * FROM alpha_sources WHERE source_hash = ?", (source_hash,))
            if source_hash
            else []
        )
    body = json.dumps({"runs": run, **tables, "alpha_sources": sources}).encode()
    with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tar:
        _add(tar, "manifest.json", _manifest("run", run_id=run_id))
        _add(tar, "run.json", body)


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
        found = json.loads(_member(tar, "manifest.json", 1 << 16))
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


def import_run(store: Any, bundle: Path) -> dict[str, Any]:
    """Write the run of ``bundle`` into the main's ``store``; returns ``{run_id, imported}``."""
    with tarfile.open(bundle, "r:") as tar:
        body = json.loads(_member(tar, "run.json", MAX_RUN_JSON_BYTES))
    runs = body.get("runs") if isinstance(body, dict) else None
    if not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0], dict):
        raise ConfigError("the result bundle holds no run")
    run = runs[0]
    run_id = str(run.get("id") or "")
    with store._tx() as conn:
        found = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if found is not None:
            same = {k: _encode(found[k]) for k in found.keys()} == run  # noqa: SIM118 - sqlite3.Row
            if not same:
                raise ConfigError(f"run {run_id} is already in the main's store with other rows")
            return {"run_id": run_id, "imported": False}
        for source in body.get("alpha_sources") or []:
            known = conn.execute(
                "SELECT sha256 FROM alpha_sources WHERE source_hash = ?", (source["source_hash"],)
            ).fetchone()
            if known is None:
                _insert(conn, "alpha_sources", source)
            elif known[0] != source["sha256"]:
                raise ConfigError("the run's alpha source clashes with another source of the main")
        _insert(conn, "runs", run)
        for table in RUN_TABLES:
            for row in body.get(table) or []:
                if row.get("run_id") != run_id:
                    raise ConfigError(f"a {table} row of the bundle belongs to another run")
                _insert(conn, table, row)
    return {"run_id": run_id, "imported": True}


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


__all__ = ["export_dataset", "export_run", "import_dataset", "import_run", "manifest"]
