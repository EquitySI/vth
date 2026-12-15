"""The record of a prebuilt-wheel install (PLG-43; Spec 37 sections 3 and 6.1).

pip records a wheel install in ``direct_url.json`` with the temporary ``file://`` URL vth
unpacked it from, which names no source. So every wheel install or update appends one audit line
to ``~/.vector-trading/plugins/wheel-installs.jsonl``: the package id, its distribution name and
version, the catalog repository and source id, the wheel's path in that repository and its
SHA-256, and the environment (the first 16 hex characters of the SHA-256 of ``sys.prefix``, as
the plugin lock). A line is never rewritten: an update appends a new one and the old one stays.

:func:`wheel_source` turns an installed distribution back into the ``wheel`` source of a list
item: the newest line of this environment whose name, version, file name and SHA-256 match what
pip recorded. A wheel install without a matching line (one made before this record existed)
keeps the ``other`` source. The file holds no secret and no file content; it is rotated to
``.1`` at 1 MiB, and both files are read.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Final
from urllib.parse import unquote, urlsplit

from vector_trading.errors import ConfigError
from vector_trading.services.plugin_sources import _check_url, _clean, namespaced_id

__all__ = ["MAX_BYTES", "make_record", "record_path", "wheel_source", "write_record"]

MAX_BYTES: Final = 1_048_576
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FILE = re.compile(
    r"wheels/[a-z0-9][a-z0-9._-]{0,99}/[A-Za-z0-9_.!+-]{1,64}/[A-Za-z0-9_.!+-]{1,200}\.whl"
)
_SOURCE_ID = re.compile(r"[a-z0-9-]{1,32}")
_FIELDS = ("id", "name", "version", "source", "repo", "file", "sha256")


def record_path() -> Path:
    return Path.home() / ".vector-trading" / "plugins" / "wheel-installs.jsonl"


def _env() -> str:
    return hashlib.sha256(sys.prefix.encode("utf-8")).hexdigest()[:16]


def _valid(line: Mapping[str, Any]) -> dict[str, str] | None:
    """The fields of a record line, or ``None`` when any is missing or breaks its rule."""
    if line.get("kind") != "wheel" or not all(isinstance(line.get(f), str) for f in _FIELDS):
        return None
    fields = {f: str(line[f]) for f in _FIELDS}
    if namespaced_id(fields["id"]) is None or fields["name"] != fields["id"]:
        return None
    try:
        _check_url(fields["repo"])
    except ConfigError:
        return None
    if not (
        _SOURCE_ID.fullmatch(fields["source"])
        and _FILE.fullmatch(fields["file"])
        and _SHA256.fullmatch(fields["sha256"])
        and fields["file"].split("/")[1:3] == [fields["id"], fields["version"]]
    ):
        return None
    return fields


def make_record(
    *,
    package_id: str,
    version: str,
    source: str,
    repo: str,
    file: str,
    sha256: str,
    wall: Callable[[], float] = time.time,
) -> dict[str, str]:
    """The audit line of one wheel install; ``ConfigError`` when a field breaks its rule, so an
    install refuses before pip runs rather than leave a package it cannot record."""
    line = {
        "time": datetime.fromtimestamp(wall(), UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "env": _env(),
        "kind": "wheel",
        "id": package_id,
        "name": package_id,
        "version": version,
        "source": source,
        "repo": repo,
        "file": file,
        "sha256": sha256,
    }
    if _valid(line) is None:
        raise ConfigError(
            f"cannot record the wheel install of {_clean(package_id, 100)} {_clean(version, 64)} "
            f"from {_clean(repo, 200)}: {_clean(file, 200)}; nothing was installed"
        )
    return line


def write_record(line: Mapping[str, str]) -> None:
    """Append ``line`` (from :func:`make_record`); the caller holds the plugin lock."""
    path = record_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size >= MAX_BYTES:
        os.replace(path, path.with_name(path.name + ".1"))
    with open(path, "a", encoding="utf-8") as out:
        out.write(json.dumps(dict(line), separators=(",", ":"), ensure_ascii=True) + "\n")
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(0o600)


def _lines() -> Iterator[dict[str, Any]]:
    """Every parsable line, oldest first: the rotated file, then the current one."""
    path = record_path()
    for name in (path.with_name(path.name + ".1"), path):
        try:
            text = name.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for raw in text.splitlines():
            with contextlib.suppress(ValueError):
                line = json.loads(raw)
                if isinstance(line, dict):
                    yield line


def _archive(direct: Mapping[str, Any]) -> tuple[str, str | None] | None:
    """``(file name, sha256 or None)`` of a ``direct_url.json`` for a local wheel file."""
    url = direct.get("url")
    info = direct.get("archive_info")
    if not isinstance(url, str) or not isinstance(info, dict):
        return None
    parts = urlsplit(url)
    if parts.scheme != "file":
        return None
    name = PurePosixPath(unquote(parts.path)).name
    hashes = info.get("hashes")
    digest = hashes.get("sha256") if isinstance(hashes, dict) else None
    if digest is None and isinstance(info.get("hash"), str):
        algorithm, _, value = str(info["hash"]).partition("=")
        digest = value if algorithm == "sha256" else None
    return name, digest if isinstance(digest, str) else None


def wheel_source(name: str, version: str, direct: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ``wheel`` source of the distribution ``name`` ``version`` whose ``direct_url.json``
    is ``direct``; ``None`` when no record line of this environment matches it."""
    found = _archive(direct)
    if found is None:
        return None
    file_name, digest = found
    env = _env()
    match: dict[str, str] | None = None
    for line in _lines():
        fields = _valid(line)
        if (
            fields is None
            or line.get("env") != env
            or fields["name"] != name
            or fields["version"] != version
            or PurePosixPath(fields["file"]).name != file_name
            or (digest is not None and digest != fields["sha256"])
        ):
            continue
        match = fields
    if match is None:
        return None
    return {"kind": "wheel", **{f: match[f] for f in _FIELDS}}
