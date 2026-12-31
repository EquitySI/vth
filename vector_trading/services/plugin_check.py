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
import re
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from importlib import metadata
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import unquote, urlsplit

from vector_trading.errors import DataError
from vector_trading.services.plugin_sources import _clean, _normalize, namespaced_id

if TYPE_CHECKING:
    from vector_trading.services.plugin_manager import PluginSpec

CHECK_TIMEOUT = 60.0
NO_REPORT = "the check printed no report"
STATUSES = ("ok", "broken", "not_installed")
PackageKind = Literal["connector", "execution", "dataset", "harness"]
#: The entry-point groups of the package kinds (Spec 41 section 4) and the ``kind`` of a list item.
#: ``extensions.contracts.KIND_OF_GROUP`` names the same ones; a test keeps them in step.
GROUP_KIND: dict[str, PackageKind] = {
    "vector_trading.connectors": "connector",
    "vector_trading.execution": "execution",
    "vector_trading.sources": "dataset",
    "vector_trading.harnesses": "harness",
}
#: The manifest ``kind`` (``source`` is the former name of ``dataset``) to the ``kind`` of a list
#: item.
MANIFEST_KIND: dict[str, PackageKind] = {
    "connector": "connector",
    "execution": "execution",
    "dataset": "dataset",
    "source": "dataset",
    "harness": "harness",
}

_GIT_CONFIG_VARIABLE = re.compile(r"GIT_CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+)")
#: Caller variables that would undo or break the git settings.
_OVERRIDES = frozenset({"GIT_ALLOW_PROTOCOL", "GIT_CONFIG_PARAMETERS", "GIT_PROTOCOL_FROM_USER"})
#: ``git rev-parse --local-env-vars`` (git 2.43) and ``GIT_NAMESPACE``: they point git at
#: another repository, object store, index, work tree, history or ref set than the one vth
#: cloned, so a caller's value would make vth judge (or pip build) something else.
# fmt: off
_LOCATION = frozenset({
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_CONFIG", "GIT_DIR",
    "GIT_GRAFT_FILE", "GIT_IMPLICIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_INTERNAL_SUPER_PREFIX",
    "GIT_NAMESPACE", "GIT_NO_REPLACE_OBJECTS", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX",
    "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_WORK_TREE",
})
# fmt: on
#: git reads attributes from a tree, not from the files it checks out: this empty tree by
#: default, and for pip's clone the commit vth inspected, so no other branch's
#: ``.gitattributes`` can change a file pip builds from. The person's attribute files apply.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_DROPPED = _OVERRIDES | _LOCATION | {"GIT_ATTR_SOURCE"}


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _child_env(base: Mapping[str, str]) -> dict[str, str]:
    """The environment of every git, pip and check process (Spec 37 section 7.2).

    No ``VT_*`` variable, none of the variables that override git settings or point git at
    another repository, then ``GIT_TERMINAL_PROMPT=0``, ``GIT_ATTR_SOURCE`` set to the empty
    tree and the seven git settings, which take precedence over the person's global and
    system git config. ``transfer.bundleURI=false``: a server may otherwise send a clone to
    bundles on other hosts when the person has turned bundle URIs on.
    ``PIP_DISABLE_PIP_VERSION_CHECK=1``: pip before 25 does not hand that flag of its command
    line to the pip it starts for the build, which would ask the index for ``pip`` too.
    """
    env = {
        key: value
        for key, value in base.items()
        if not key.startswith("VT_")
        and key not in _DROPPED
        and not _GIT_CONFIG_VARIABLE.fullmatch(key)
    }
    settings = (
        ("protocol.allow", "never"),
        (f"protocol.{_pm().GIT_PROTOCOL}.allow", "user"),
        ("http.followRedirects", "false"),
        ("filter.lfs.process", ""),
        ("filter.lfs.smudge", ""),
        ("filter.lfs.required", "true"),
        ("transfer.bundleURI", "false"),
    )
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ATTR_SOURCE"] = EMPTY_TREE
    env["GIT_CONFIG_COUNT"] = str(len(settings))
    for index, (key, value) in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


# ---------------------------------------------------------------------- direct_url.json


def _strip_url(url: str) -> str:
    """``url`` as its scheme, host (with port) and path only: no user, password, query or
    fragment. A URL that does not parse keeps its cleaned text up to the first ``?`` or ``#``."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        return _clean(re.split(r"[?#]", url, maxsplit=1)[0])
    if ":" in host:
        host = f"[{host}]"  # an IPv6 address
    netloc = host if port is None else f"{host}:{port}"
    rest = url.strip()[len(parts.scheme) + 1 :] if parts.scheme else url.strip()
    slashes = "//" if parts.netloc or rest.startswith("//") else ""
    scheme = f"{parts.scheme}:" if parts.scheme else ""
    return _clean(f"{scheme}{slashes}{netloc}{parts.path}")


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
        folder = document.get("subdirectory")
        folder = _clean(folder, 200) if isinstance(folder, str) and folder else None
        return {"kind": "git", "url": _strip_url(url), "commit": commit, "folder": folder}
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


# ---------------------------------------------------------------------- what is installed


def _entry_package(value: str) -> str:
    """The top-level import package of an entry point value (``pkg.mod:attr [extra]``)."""
    return value.partition(":")[0].strip().partition(".")[0]


def _others(
    dists: Iterable[metadata.Distribution], catalog: Iterable[str]
) -> list[tuple[str, metadata.Distribution, str, list[metadata.EntryPoint]]]:
    """``(name, dist, group, entries)`` for each distribution outside the catalog that
    registers one of these groups: sorted by name, one per group (Spec 41 section 9.1).
    It reads metadata only and imports nothing."""
    skip = set(catalog)
    seen: dict[str, metadata.Distribution] = {}
    for dist in dists:
        try:
            name = _normalize(dist.metadata["Name"] or "")
        except (KeyError, OSError, ValueError):
            continue
        if name and name not in skip and name not in seen:
            seen[name] = dist
    found = []
    for name in sorted(seen):
        try:
            entry_points = list(seen[name].entry_points)
        except (OSError, ValueError):
            continue
        for group in sorted(GROUP_KIND):
            entries = sorted((e for e in entry_points if e.group == group), key=lambda e: e.name)
            if entries:
                found.append((name, seen[name], group, entries))
    return found


def _folder_stage_problem(
    name: str, group: str, stage: Path
) -> tuple[str | None, str | None, str | None]:
    """``(error, version, package)`` for a folder install (Spec 37 section 6 step 5, CCR-37-4):
    the stage holds exactly one dist-info of ``name`` and the one top-level package that its
    entry points of ``group`` name, and nothing else."""
    names = sorted(entry.name for entry in stage.iterdir()) if stage.is_dir() else []
    shown = ", ".join(_clean(entry, 80) for entry in names) or "nothing"

    def refuse(problem: str) -> tuple[str | None, str | None, str | None]:
        return f"the staged build holds {problem} (found: {shown})", None, None

    infos = [n for n in names if n.endswith(".dist-info") and (stage / n).is_dir()]
    if len(infos) != 1:
        return refuse("not exactly one <package>-<version>.dist-info/")
    dist = metadata.PathDistribution(stage / infos[0])
    if _normalize(dist.metadata["Name"] or "") != name or not dist.version:
        return refuse(f"a dist-info that is not {name}'s")
    packages = {_entry_package(entry.value) for entry in dist.entry_points if entry.group == group}
    if len(packages) != 1:
        return refuse(f"{len(packages)} packages named by its {group} entry points, not one")
    (package,) = packages
    extra = [n for n in names if n not in (infos[0], package)]
    if extra:
        return refuse("extra entries " + ", ".join(_clean(n, 80) for n in extra))
    if not (stage / package).is_dir():
        return refuse(f"no {package}/ folder")
    return None, dist.version, package


def _namespaced_stage_problem(
    name: str, group: str, package: str, stage: Path
) -> tuple[str | None, str | None]:
    """``(error, version)`` for a namespaced package (CCR-37-14): the stage holds exactly
    ``vth/`` and one dist-info of ``name``; below ``vth/`` only ``community_<owner_>/<slug_>/``
    (``package``), with no ``__init__.py`` above that folder, and every entry point of ``group``
    names a module inside ``package``."""
    names = sorted(entry.name for entry in stage.iterdir()) if stage.is_dir() else []

    def listing(folder: Path) -> list[str]:
        return sorted(entry.name for entry in folder.iterdir()) if folder.is_dir() else []

    def refuse(problem: str, found: list[str] = names) -> tuple[str | None, str | None]:
        shown = ", ".join(_clean(entry, 80) for entry in found) or "nothing"
        return f"the staged build holds {problem} (found: {shown})", None

    infos = [n for n in names if n.endswith(".dist-info") and (stage / n).is_dir()]
    if len(infos) != 1:
        return refuse("not exactly one <package>-<version>.dist-info/")
    extra = [n for n in names if n not in (infos[0], "vth")]
    if extra or not (stage / "vth").is_dir():
        return refuse(
            "extra entries " + ", ".join(_clean(n, 80) for n in extra) if extra else "no vth/"
        )
    dist = metadata.PathDistribution(stage / infos[0])
    if _normalize(dist.metadata["Name"] or "") != _normalize(name) or not dist.version:
        return refuse(f"a dist-info that is not {name}'s")
    _vth, community, slug = package.split(".")
    for folder, inner in ((stage / "vth", community), (stage / "vth" / community, slug)):
        found = listing(folder)
        if found != [inner] or not (folder / inner).is_dir():
            where = folder.relative_to(stage).as_posix()
            return refuse(f"in {where}/ more than {inner}/ (no __init__.py there)", found)
    entries = [entry for entry in dist.entry_points if entry.group == group]
    outside = [
        e.value
        for e in entries
        if not (e.value.partition(":")[0].strip() + ".").startswith(package + ".")
    ]
    if not entries or outside:
        return refuse(f"{group} entry points outside {package}: " + ", ".join(outside[:3]))
    return None, dist.version


def _namespace_problem(name: str, entries: list[metadata.EntryPoint]) -> str | None:
    """In the child: a namespaced package must load as ``vth.community_<owner_>.<slug_>``, with
    ``vth`` and ``vth.community_<owner_>`` implicit namespace packages (CCR-37-14)."""
    from vector_trading.extensions import ids

    parts = namespaced_id(name)
    if parts is None:
        return None
    package = ids.import_path(*parts)
    for entry in entries:
        module = entry.value.partition(":")[0].strip()
        if not (module + ".").startswith(package + "."):
            return f"{name}: the entry point {entry.name} is outside {package}"
    import importlib

    importlib.import_module(package)
    for parent in ("vth", package.rpartition(".")[0]):
        loaded = sys.modules.get(parent)
        if loaded is None or getattr(loaded, "__file__", None) is not None:
            return f"{name}: {parent} must be a namespace package, with no __init__.py"
    return None


def _stage_problem(spec: PluginSpec, stage: Path) -> tuple[str | None, str | None]:
    """``(error, version)``: the stage holds exactly ``<package>/`` and one dist-info, whose
    metadata gives the staged version."""
    names = sorted(entry.name for entry in stage.iterdir()) if stage.is_dir() else []
    pattern = re.compile(re.escape(spec.package) + r"-([^-/]+)\.dist-info")
    infos = [name for name in names if pattern.fullmatch(name) and (stage / name).is_dir()]
    package = spec.package if (stage / spec.package).is_dir() else None
    extra = [name for name in names if name not in infos and name != package]
    if len(infos) == 1 and package is not None and not extra:
        version = metadata.PathDistribution(stage / infos[0]).version
        if isinstance(version, str) and version:
            return None, version
        return f"the staged {infos[0]} names no version", None
    shown = ", ".join(_clean(name, 80) for name in names) or "nothing"
    if extra:
        problem = "extra entries " + ", ".join(_clean(name, 80) for name in extra)
    else:
        problem = f"not exactly {spec.package}/ and one {spec.package}-<version>.dist-info/"
    return f"the staged build holds {problem} (found: {shown})", None


# ---------------------------------------------------------------------- inside the child


def _source_classes(value: object) -> list[Any]:
    """The ``Source`` classes an entry point value names: a class, a tuple or list of them, or
    a zero-argument callable returning those (Spec 41 section 4)."""
    if isinstance(value, type):
        return [value]
    if isinstance(value, tuple | list):
        return [cls for item in value for cls in _source_classes(item)]
    if callable(value):
        return _source_classes(value())
    raise TypeError(f"an entry point must name a Source class, not {type(value).__name__}")


def _connector_provides(entries: list[metadata.EntryPoint], conform: bool) -> list[str]:
    from vector_trading.connectors import registry
    from vector_trading.connectors.errors import ConnectorConfigError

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
        packages = {_normalize(entry.dist.name) for entry in entries if entry.dist is not None}
        for lost in registry.broken():  # the list shows it with its error and does not raise
            if _normalize(lost.package) in packages:
                raise ConnectorConfigError(lost.error)
    finally:
        registry.clear()
    if conform:
        from vector_trading.extensions.testing import check_connector

        for cls in classes:
            check_connector(cls)
    return provides


def _algo_provides(spec: PluginSpec, conform: bool) -> list[str]:
    from vector_trading.services.execution.algos import OFFICIAL_PACKAGES
    from vector_trading.services.execution.discovery import algo_package, read_packages

    found, wanted = read_packages(), _normalize(spec.name)
    for problem in found.problems:  # one of another package says nothing about this one
        if _normalize(problem.package) == wanted:
            raise problem.error
    owners = {name: algo_package(name) for name in found.algos}
    owners |= {name: OFFICIAL_PACKAGES[name] for name in found.beside}
    algos = {**found.algos, **found.beside}
    names = sorted(name for name, owner in owners.items() if _normalize(owner) == wanted)
    if conform:
        from vector_trading.extensions.testing import check_algo

        for name in names:
            check_algo(algos[name], lint=False)
    return names


def _source_provides(
    dist: metadata.Distribution, entries: list[metadata.EntryPoint], as_loaded: bool
) -> list[str]:
    """The source ids of ``dist``. Who may take an id of the core, or one that has a plugin, is the
    loader's rule (``sources.claim_problem``). ``as_loaded``: also ask what the loader asks then,
    the proof of the install, which a stage does not have yet."""
    from vector_trading.connectors import install_proof
    from vector_trading.extensions.testing import check_source
    from vector_trading.services.sources import (
        CORE_SOURCES,
        _claim_problem,
        claim_problem,
        install_command,
    )

    package = dist.metadata["Name"]
    classes = [cls for entry in entries for cls in _source_classes(entry.load())]
    ids = []
    for cls in classes:
        check_source(cls)
        refused = claim_problem(cls, package)
        if refused is not None:
            built_in = f"source id '{cls.id}' is already served by a built-in source"
            raise ValueError(built_in if cls.id in CORE_SOURCES else refused)
        if cls.id in CORE_SOURCES and as_loaded:
            install_proof.record_origin(cls, dist)
            unproved = _claim_problem(cls, package)
            if unproved is not None:
                raise ValueError(f"{unproved} Run: {install_command(cls.id)}")
        ids.append(cls.id)
    if len(set(ids)) != len(ids):
        raise ValueError("two classes of this package serve the same source id")
    return sorted(ids)


def _blank(name: str, status: str = "not_installed", error: str | None = None) -> dict[str, Any]:
    return {
        "name": name, "status": status, "version": None, "commit": None, "provides": [],
        "error": error,
    }  # fmt: skip


def _check_item(spec: PluginSpec, conform: bool = False, as_loaded: bool = False) -> dict[str, Any]:
    """One item as a new process sees it: status, version, commit, provides and error.
    ``conform``: also run the conformance function of Spec 41 section 6 (a package outside the
    catalog). ``as_loaded``: a source that takes an id of the core over must also be proved."""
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
        problem = _namespace_problem(spec.name, entries)
        if problem is not None:
            return {**item, "status": "broken", "error": _clean(problem)}
        if spec.kind == "connector":
            provides = _connector_provides(entries, conform)
        elif spec.kind == "execution":
            provides = _algo_provides(spec, conform)
        elif spec.kind == "harness":
            from vector_trading.services.plugin_check_harness import harness_provides

            provides = harness_provides(dist, entries)
        else:
            provides = _source_provides(dist, entries, as_loaded)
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
    """``--check [--only NAME [--group GROUP]] [--discover]``: print the items as one JSON list
    on the last stdout line. ``--only`` with a ``--group`` names a distribution outside the
    catalog; ``--discover`` (``vth plugins list``) adds every other distribution that registers a
    group, and asks for the proof of a source that takes an id of the core over."""
    parser = argparse.ArgumentParser(prog="plugin_manager", add_help=False)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only")
    parser.add_argument("--group", choices=sorted(GROUP_KIND))
    parser.add_argument("--discover", action="store_true")
    args = parser.parse_args(argv)
    if not args.check:
        return 2
    pm = _pm()
    items: list[dict[str, Any]] = []
    with _stdout_to_stderr():
        if args.only and args.group:
            spec = pm.PluginSpec(args.only, GROUP_KIND[args.group], args.group, "")
            items.append(_check_item(spec, conform=True))
        else:
            specs = [pm.find(args.only)] if args.only else list(pm.CATALOG)
            items.extend(_check_item(spec) for spec in specs)
        if args.discover:
            for name, _dist, group, entries in _others(
                pm._distributions(), [s.name for s in pm.CATALOG]
            ):
                spec = pm.PluginSpec(
                    name, GROUP_KIND[group], group, _entry_package(entries[0].value)
                )
                items.append({**_check_item(spec, conform=True, as_loaded=True), "group": group})
    sys.stdout.write(json.dumps(items, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0


# ---------------------------------------------------------------------- in the parent


def _broken(names: list[str], message: str) -> dict[str, dict[str, Any]]:
    return {name: _blank(name.partition(":")[0], "broken", message) for name in names}


def _valid_item(item: object, key: str) -> bool:
    name, _, group = key.partition(":")
    if not isinstance(item, dict) or item.get("name") != name:
        return False
    if group and item.get("group") != group:
        return False
    if item.get("status") not in STATUSES:
        return False
    if any(item.get(field) is not None and not isinstance(item.get(field), str)
           for field in ("version", "commit", "error")):  # fmt: skip
        return False
    provides = item.get("provides")
    return isinstance(provides, list) and all(isinstance(value, str) for value in provides)


def _parse_report(stdout: str, keys: list[str]) -> dict[str, dict[str, Any]]:
    """The child's last stdout line, or every item ``broken`` when it is not a valid report.
    ``keys`` are the expected items in order: ``name``, or ``name:group`` outside the catalog."""
    lines = [line for line in stdout.splitlines() if line.strip()]
    try:
        found = json.loads(lines[-1]) if lines else None
    except ValueError:
        found = None
    if not isinstance(found, list) or len(found) != len(keys):
        return _broken(keys, NO_REPORT)
    if not all(_valid_item(item, key) for item, key in zip(found, keys, strict=True)):
        return _broken(keys, NO_REPORT)
    report = {}
    for item, key in zip(found, keys, strict=True):
        error = item.get("error")
        report[key] = {
            "name": item["name"],
            "status": item["status"],
            "version": item.get("version"),
            "commit": item.get("commit"),
            "provides": sorted(item["provides"]),
            "error": _clean(error) if isinstance(error, str) else None,
        }
    return report


def _check(
    only: str | None,
    stage: Path | None = None,
    group: str | None = None,
    discover: Iterable[tuple[str, str]] = (),
) -> dict[str, dict[str, Any]]:
    """Run the check child in a new empty folder; ``stage`` goes first on ``PYTHONPATH``.
    ``group`` names the group of ``only`` when it is outside the catalog; ``discover`` is the
    ``(name, group)`` of every other distribution to check in the same child. The report is
    keyed by ``name`` (``name:group`` for a discovered one)."""
    pm = _pm()
    keys = [only] if only else [spec.name for spec in pm.CATALOG]
    argv = [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    if only:
        argv += ["--only", only]
    if group:
        argv += ["--group", group]
    found = list(discover)
    if found:
        argv.append("--discover")
        keys += [f"{name}:{group}" for name, group in found]
    extra: dict[str, str] = {}
    if stage is not None:
        rest = os.environ.get("PYTHONPATH", "")
        extra["PYTHONPATH"] = os.pathsep.join([str(stage), rest]) if rest else str(stage)
    with tempfile.TemporaryDirectory(prefix="vth-plugin-check-") as empty:
        try:
            done = pm._run(argv, timeout=CHECK_TIMEOUT, cwd=Path(empty), extra_env=extra)
        except DataError as error:
            if "took longer than" in str(error):
                return _broken(keys, f"the check took longer than {CHECK_TIMEOUT:.0f} s")
            return _broken(keys, _clean(str(error)))
    return _parse_report(done.stdout or "", keys)
