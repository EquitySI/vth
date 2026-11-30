"""The check of ``vth plugins`` (Spec 37 sections 3 and 8): what an installed distribution
records, the check child that loads the packages in a new process, and the reading of its report.

The child runs as ``python -P -m vector_trading.services.plugin_manager --check [--only NAME]``
in a new empty folder; its last stdout line is one JSON list of items. ``_run`` and
``_distribution`` are looked up on ``plugin_manager`` at call time (tests replace them there).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from importlib import metadata
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit, urlunsplit

from vector_trading.errors import DataError
from vector_trading.services.plugin_sources import _clean, _normalize

if TYPE_CHECKING:
    from vector_trading.services.plugin_manager import PluginSpec

CHECK_TIMEOUT = 60.0
NO_REPORT = "the check printed no report"
STATUSES = ("ok", "broken", "not_installed")


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


# ---------------------------------------------------------------------- direct_url.json


def _strip_url(url: str) -> str:
    """``url`` without a user or password."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return _clean(url)
    return _clean(urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2])))


def _source(dist: metadata.Distribution) -> dict[str, Any] | None:
    """The ``source`` of a ``vt.plugins.list.v1`` item, from ``direct_url.json``."""
    try:
        text = dist.read_text("direct_url.json")
        document = json.loads(text) if text else None
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    url = document.get("url")
    url = url if isinstance(url, str) else ""
    vcs = document.get("vcs_info")
    if isinstance(vcs, dict):
        commit = vcs.get("commit_id")
        commit = commit if isinstance(commit, str) else None
        return {"kind": "git", "url": _strip_url(url), "commit": commit}
    folder = document.get("dir_info")
    if isinstance(folder, dict):
        parts = urlsplit(url)
        path = unquote(parts.path) if parts.scheme == "file" else _strip_url(url)
        return {"kind": "folder", "path": path, "editable": folder.get("editable") is True}
    return {"kind": "other", "url": _strip_url(url)}


def _state(dist: metadata.Distribution | None) -> dict[str, Any] | None:
    """``before`` or ``after`` of a change: ``{"version", "commit"}`` or ``None``."""
    if dist is None:
        return None
    source = _source(dist)
    commit = source.get("commit") if source and source["kind"] == "git" else None
    return {"version": dist.version, "commit": commit}


# ---------------------------------------------------------------------- inside the child


def _connector_provides(entries: list[metadata.EntryPoint]) -> list[str]:
    from vector_trading.connectors import registry

    registry.clear()
    try:
        classes = []
        for entry in entries:
            classes.extend(registry.register_all(entry.load()))
        provides = sorted(
            {f"{cls.id}:{env.value}" for cls in classes for env in cls.capabilities.environments}
        )
        registry.clear()
        registry.describe_all()
    finally:
        registry.clear()
    return provides


def _algo_provides(spec: PluginSpec) -> list[str]:
    from vector_trading.services.execution.plugins import algo_package, discover_algos

    algos = discover_algos()
    return sorted(name for name in algos if _normalize(algo_package(name)) == spec.name)


def _blank(name: str, status: str = "not_installed", error: str | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "status": status,
        "version": None,
        "commit": None,
        "provides": [],
        "error": error,
    }


def _check_item(spec: PluginSpec) -> dict[str, Any]:
    """One item as a new process sees it: status, version, commit, provides and error."""
    item = _blank(spec.name)
    dist = _pm()._distribution(spec.name)
    if dist is None:
        return item
    item.update(_state(dist) or {})
    entries = sorted(
        (entry for entry in dist.entry_points if entry.group == spec.group),
        key=lambda entry: entry.name,
    )
    if not entries:
        error = f"{spec.name} declares no entry point in {spec.group}"
        return {**item, "status": "broken", "error": error}
    try:
        if spec.kind == "connectors":
            provides = _connector_provides(entries)
        else:
            provides = _algo_provides(spec)
    except (Exception, SystemExit) as error:
        return {**item, "status": "broken", "error": _clean(f"{type(error).__name__}: {error}")}
    return {**item, "status": "ok", "provides": provides}


@contextlib.contextmanager
def _stdout_to_stderr() -> Iterator[None]:
    """Send file descriptor 1 to stderr while plugin code runs, so only the report is stdout."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def child_main(argv: list[str] | None = None) -> int:
    """``--check [--only NAME]``: print the items as one JSON list on the last stdout line."""
    parser = argparse.ArgumentParser(prog="plugin_manager", add_help=False)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only")
    args = parser.parse_args(argv)
    if not args.check:
        return 2
    pm = _pm()
    specs = [pm.find(args.only)] if args.only else list(pm.CATALOG)
    with _stdout_to_stderr():
        items = [_check_item(spec) for spec in specs]
    sys.stdout.write(json.dumps(items, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0


# ---------------------------------------------------------------------- in the parent


def _broken(names: list[str], message: str) -> dict[str, dict[str, Any]]:
    return {name: _blank(name, "broken", message) for name in names}


def _valid_item(item: object, name: str) -> bool:
    if not isinstance(item, dict) or item.get("name") != name:
        return False
    if item.get("status") not in STATUSES:
        return False
    if any(item.get(key) is not None and not isinstance(item.get(key), str)
           for key in ("version", "commit", "error")):  # fmt: skip
        return False
    provides = item.get("provides")
    return isinstance(provides, list) and all(isinstance(value, str) for value in provides)


def _parse_report(stdout: str, names: list[str]) -> dict[str, dict[str, Any]]:
    """The child's last stdout line, or every item ``broken`` when it is not a valid report."""
    lines = [line for line in stdout.splitlines() if line.strip()]
    try:
        found = json.loads(lines[-1]) if lines else None
    except ValueError:
        found = None
    if not isinstance(found, list) or len(found) != len(names):
        return _broken(names, NO_REPORT)
    if not all(_valid_item(item, name) for item, name in zip(found, names, strict=True)):
        return _broken(names, NO_REPORT)
    report = {}
    for item in found:
        error = item.get("error")
        report[item["name"]] = {
            "name": item["name"],
            "status": item["status"],
            "version": item.get("version"),
            "commit": item.get("commit"),
            "provides": sorted(item["provides"]),
            "error": _clean(error) if isinstance(error, str) else None,
        }
    return report


def _check(only: str | None, stage: Path | None = None) -> dict[str, dict[str, Any]]:
    """Run the check child in a new empty folder; ``stage`` goes first on ``PYTHONPATH``."""
    pm = _pm()
    names = [only] if only else [spec.name for spec in pm.CATALOG]
    argv = [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    if only:
        argv += ["--only", only]
    extra: dict[str, str] = {}
    if stage is not None:
        rest = os.environ.get("PYTHONPATH", "")
        extra["PYTHONPATH"] = os.pathsep.join([str(stage), rest]) if rest else str(stage)
    with tempfile.TemporaryDirectory(prefix="vth-plugin-check-") as empty:
        try:
            done = pm._run(argv, timeout=CHECK_TIMEOUT, cwd=Path(empty), extra_env=extra)
        except DataError as error:
            if "took longer than" in str(error):
                return _broken(names, f"the check took longer than {CHECK_TIMEOUT:.0f} s")
            return _broken(names, _clean(str(error)))
    return _parse_report(done.stdout or "", names)
