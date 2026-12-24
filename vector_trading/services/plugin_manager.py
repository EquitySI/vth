"""The plugin packages: list, install, update and remove them (Spec 37).

The catalog names two packages and no URL. A change runs only from a person's own terminal (the
CLI checks that first), takes one lock per Python environment, reads the source before pip runs,
builds it into a stage, checks the stage in a new Python process and only then installs it.
Every git, pip and check process goes through :func:`_run` with the environment of
:func:`_child_env`: no ``VT_*`` variable, and git settings that refuse redirects, submodules, Git
LFS files and every protocol but https.

``python -P -m vector_trading.services.plugin_manager --check [--only NAME]`` is the check child:
it loads the installed packages and prints one JSON list of items as its last stdout line.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids
from vector_trading.extensions.release import other_version
from vector_trading.services import plugin_lines
from vector_trading.services.plugin_check import _DROPPED as _DROPPED
from vector_trading.services.plugin_check import EMPTY_TREE as EMPTY_TREE
from vector_trading.services.plugin_check import (
    GROUP_KIND,
    MANIFEST_KIND,
    _check,
    _child_env,
    _entry_package,
    _folder_stage_problem,
    _namespaced_stage_problem,
    _others,
    _source,
    _stage_problem,
    _state,
    child_main,
)
from vector_trading.services.plugin_sources import (
    NameMismatch,
    _announce,
    _check_commit,
    _check_folder,
    _check_folder_name,
    _check_url,
    _clean,
    _inspect,
    _normalize,
    _pip,
    _require_git,
    _require_pip,
    _resolve_head,
    namespaced_id,
)
from vector_trading.services.plugin_sources.compiled import stage_problem

__all__ = [
    "CATALOG",
    "GIT_PROTOCOL",
    "RESTART",
    "PluginSpec",
    "find",
    "install",
    "list_plugins",
    "main",
    "remove",
    "update",
]


@dataclass(frozen=True)
class PluginSpec:
    """One catalog row (Spec 37 section 2)."""

    name: str
    kind: Literal["connector", "execution", "dataset"]
    group: str
    package: str


CATALOG: tuple[PluginSpec, ...] = (
    PluginSpec(
        "vector-trading-connectors",
        "connector",
        "vector_trading.connectors",
        "vector_trading_connectors",
    ),
    PluginSpec(
        "vector-trading-exec",
        "execution",
        "vector_trading.execution",
        "vector_trading_exec",
    ),
)

#: The one protocol git may use. Read at call time; the functional tests set ``"file"``.
GIT_PROTOCOL = "https"

RESTART = "Restart vth serve, the desktop app and any paper, live or exec run to load the change."

PIP_TIMEOUT = 900.0
UNINSTALL_TIMEOUT = 120.0

Notice = Callable[[str], None]
Progress = Callable[..., None]

# ---------------------------------------------------------------------- catalog and text


def find(name: str) -> PluginSpec:
    """The catalog row of ``name`` (PEP 503-normalized); ``ConfigError`` for any other name."""
    wanted = _normalize(name)
    for spec in CATALOG:
        if spec.name == wanted:
            return spec
    known = ", ".join(spec.name for spec in CATALOG)
    raise ConfigError(
        f"unknown plugin package '{_clean(name, 100)}'; known: {known}; any other package "
        "needs --folder and a [tool.vth] manifest"
    )


_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _folder_spec(name: str, folder: str | None = None) -> PluginSpec:
    """A package outside the catalog, named with ``--folder`` (CCR-37-1): its kind and group
    come from the manifest, its package from the stage. A namespaced id (``kimnt93.ppo`` or
    ``kimnt93/ppo``) whose folder is ``<top>/<id>`` keeps the dot form, and its package is the
    import path ``vth.community_<owner_>.<slug_>`` (CCR-37-14); in a version 2 repository the
    folder is ``<kind>/<owner>/<name>/<version>``."""
    if (parts := namespaced_id(name)) is not None:
        if folder is None or (
            folder.partition("/")[2] != ".".join(parts) and tuple(folder.split("/")[1:3]) != parts
        ):
            raise ConfigError(
                f"unknown plugin package '{_clean(name, 100)}': a package id needs --folder "
                f"<kind>/{'.'.join(parts)} (data, execution or broker) or "
                f"<kind>/{'/'.join(parts)}/<version>"
            )
        return PluginSpec(".".join(parts), "dataset", "", ids.import_path(*parts))
    wanted = _normalize(name)
    if len(wanted) > 100 or not _NAME.fullmatch(wanted):
        find(name)
    return PluginSpec(wanted, "dataset", "", "")


def _installed_spec(name: str) -> PluginSpec:
    """The catalog row, or the installed distribution that registers a group, of ``name``
    (an id in either spelling names its distribution)."""
    if (parts := namespaced_id(name)) is not None:
        name = ".".join(parts)
    wanted = _normalize(name)
    if (row := _catalog(name)) is not None:
        return row
    for other, dist, group, entries in _others(_distributions(), [spec.name for spec in CATALOG]):
        if other == wanted:
            raw = str(dist.metadata["Name"] or "")
            if (parts := namespaced_id(raw)) is not None:
                return PluginSpec(raw, GROUP_KIND[group], group, ids.import_path(*parts))
            return PluginSpec(other, GROUP_KIND[group], group, _entry_package(entries[0].value))
    return find(name)


def _changes(install_mode: str, os_name: str) -> str:
    """How a person changes plugins here: ``"terminal"``, ``"by_hand"`` or ``"none"``."""
    if install_mode == "frozen_sidecar":
        return "none"
    if os_name == "nt":
        return "by_hand"
    return "terminal"


def _cli() -> str:
    """The ``vth`` next to this Python, else ``"vth"``."""
    candidate = Path(os.path.abspath(sys.executable)).parent / (
        "vth.exe" if os.name == "nt" else "vth"
    )
    return str(candidate) if candidate.is_file() else "vth"


def _install_mode() -> str:
    from vector_trading.services.updater import detect_install_mode

    return detect_install_mode()


# ---------------------------------------------------------------------- the process seam


def _what(argv: list[str]) -> str:
    if len(argv) > 2 and argv[1] == "-m" and argv[2] == "pip":
        return "pip"
    if len(argv) > 1 and argv[1] == "-P":
        return "the check"
    return Path(argv[0]).name if argv else "a process"


def _run(
    argv: list[str],
    *,
    timeout: float,
    cwd: Path | None = None,
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one git, pip or check process: an argv list, no stdin, no shell."""
    env = _child_env(os.environ)
    if extra_env:
        env.update(extra_env)
    line = plugin_lines.sink() if _what(argv) == "pip" else None
    try:
        if line is not None:  # a click change shows pip's lines as they come (CCR-41-13)
            return plugin_lines.run_streamed(argv, timeout=timeout, cwd=cwd, env=env, line=line)
        return subprocess.run(  # noqa: S603 (an argv list, never a shell)
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            cwd=cwd,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise DataError(f"{_what(argv)} took longer than {timeout:.0f} s") from None
    except OSError as error:
        reason = error.strerror or type(error).__name__
        raise DataError(f"cannot start {_what(argv)}: {_clean(reason, 200)}") from None


# ---------------------------------------------------------------------- metadata


def _distribution(name: str) -> metadata.Distribution | None:
    """The installed distribution of ``name`` in this process, or ``None``."""
    try:
        return metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return None


def _distributions() -> list[metadata.Distribution]:
    """Every distribution of this process, to read which ones register a group."""
    return list(metadata.distributions())


def list_plugins() -> dict[str, Any]:
    """``vt.plugins.list.v1`` (``plugin_list``)."""
    from vector_trading.services.plugin_list import list_plugins as listing

    return listing()


# ---------------------------------------------------------------------- changes


def _refuse_frozen() -> str:
    mode = _install_mode()
    if mode == "frozen_sidecar":
        raise ConfigError(
            "this vth is the desktop app's bundled build, which cannot install plugin packages; "
            "install vth with Python to use them"
        )
    return mode


def _lock_path() -> Path:
    digest = hashlib.sha256(sys.prefix.encode("utf-8")).hexdigest()[:16]
    return Path.home() / ".vector-trading" / "plugins" / f"{digest}.lock"


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """One change at a time per Python environment, across processes; never waits."""
    from vector_trading.services.bots._lock import FileLock

    lock = FileLock(_lock_path())
    if not lock.try_acquire():
        raise ConfigError(
            "another plugin change is running in this Python environment; wait for it to finish "
            "and run the command again"
        )
    try:
        yield
    finally:
        lock.release()


def _result(
    action: str,
    spec: PluginSpec,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    status: str,
    error: str | None = None,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "action": action,
        "name": spec.name,
        "before": before,
        "after": after,
        "status": status,
        "error": error,
        "restart_required": status == "changed",
        "manifest": manifest,
    }


def _build(
    action: str,
    spec: PluginSpec,
    before: dict[str, Any] | None,
    *,
    url: str | None,
    commit: str | None,
    path: Path | None,
    folder: str | None = None,
    dry_run: bool = False,
    installed: dict[str, Any] | None,
    notice: Notice,
    progress: Progress,
    expect_version: str | None = None,
    release: str | None = None,
) -> dict[str, Any]:
    """Steps 2 to 8 of a change for a URL (with ``commit`` or ``HEAD``) or a folder; ``folder``
    is the ``--folder`` of a URL source (CCR-37-2). ``expect_version`` is the version a catalog
    lists for ``commit``: the ``pyproject.toml`` there must hold it (CCR-37-13); ``release`` is the
    id a version 3 catalog names it by."""
    progress("resolve", 5.0, "checking git and pip")
    catalog = spec in CATALOG
    if url is not None:
        _require_git(url)
        commit = commit or _resolve_head(url)
        source = installed or {}
        if (
            not dry_run
            and source.get("kind") == "git"
            and source.get("url") == url
            and source.get("commit") == commit
            and source.get("folder") == folder
        ):
            have = spec if catalog else _installed_or_none(spec.name)
            if (
                have is not None
                and _check(have.name, group=_extra(have))[have.name]["status"] == "ok"
            ):
                return _result(action, spec, before, before, "unchanged")
    _require_pip()
    progress("inspect", 15.0, "reading the source")
    required = spec.kind if spec.kind in ("connector", "execution") else None
    try:
        found = _inspect(
            spec, url=url, commit=commit, path=path, folder=folder,
            kind=required if catalog else None,
        )  # fmt: skip
    except NameMismatch as mismatch:
        if namespaced_id(spec.name) is None:
            raise
        return _result(action, spec, before, before, "check_failed", str(mismatch))
    if expect_version is not None and found.version != expect_version:
        if release is not None:
            raise other_version(release, expect_version, str(commit), found.version)
        raise ConfigError(
            f"the catalog lists {spec.name} {expect_version} at {commit}, but its pyproject.toml "
            f"there holds version {found.version or 'none'}"
        )
    manifest = found.manifest.to_dict() if found.manifest is not None else None
    if found.manifest is not None and not catalog:
        spec = replace(
            spec, kind=MANIFEST_KIND[found.manifest.kind], group=_group_of(found.manifest.kind)
        )
    _announce(spec, url, commit, path, folder, found, notice)
    if dry_run:
        after = {"version": found.version, "commit": commit}
        return _result(action, spec, before, after, "dry_run", manifest=manifest)
    # ``^0`` names the commit object: no branch or tag can be called that, so pip cannot
    # resolve it to a ref the host named like the commit (pip prefers such refs).
    requirement = f"{spec.name} @ git+{url}@{commit}^0" if url is not None else str(path)
    if folder is not None:
        requirement += f"#subdirectory={folder}"
    pip = [sys.executable, "-m", "pip", "install", "--no-deps", "--no-input"]
    pip.append("--disable-pip-version-check")
    group = _extra(spec)
    with tempfile.TemporaryDirectory(prefix="vth-plugin-") as tmp:
        stage = Path(tmp) / "stage"
        progress("stage", 30.0, "building into a stage")
        staging = [*pip, "--target", str(stage), requirement]
        _pip(staging, "stage", timeout=PIP_TIMEOUT, url=url, commit=commit)
        if catalog:
            problem, version = _stage_problem(spec, stage)
        elif namespaced_id(spec.name) is not None:
            problem, version = _namespaced_stage_problem(spec.name, spec.group, spec.package, stage)
        else:
            problem, version, package = _folder_stage_problem(spec.name, spec.group, stage)
            spec = replace(spec, package=package or "")
        problem = problem or stage_problem(stage)
        if problem is not None:
            return _result(action, spec, before, before, "check_failed", problem, manifest)
        progress("check", 55.0, "checking the stage in a new process")
        staged = _check(spec.name, stage, group)[spec.name]
        if staged["status"] != "ok":
            error = staged["error"] or f"the staged {spec.name} is {staged['status']}"
            return _result(action, spec, before, before, "check_failed", error, manifest)
        if staged["version"] != version or staged["commit"] != commit:
            error = (
                f"the check found {spec.name} {staged['version']} at {staged['commit']}, "
                f"not the staged {version} at {commit}"
            )
            return _result(action, spec, before, before, "check_failed", _clean(error), manifest)
    progress("install", 70.0, "installing")
    installing = [*pip, "--force-reinstall", requirement]
    _pip(installing, "install", timeout=PIP_TIMEOUT, url=url, commit=commit)
    progress("verify", 90.0, "checking the install in a new process")
    found_now = _check(spec.name, None, group)[spec.name]
    if (
        found_now["status"] != "ok"
        or found_now["version"] != version
        or found_now["commit"] != commit
    ):
        error = found_now["error"] or (
            f"it reports {found_now['status']} {found_now['version']} at {found_now['commit']}, "
            f"not {version} at {commit}"
        )
        raise DataError(
            f"{spec.name} {found_now['version'] or version} is installed, but a new Python "
            f"process does not load it: {error}. Check pip's target, prefix and user settings "
            f"(python -m pip config list), or run: vth plugins remove {spec.name}"
        )
    after = {"version": version, "commit": commit}
    return _result(action, spec, before, after, "changed", manifest=manifest)


def _extra(spec: PluginSpec) -> str | None:
    """The ``--group`` of the check child: only for a package outside the catalog."""
    return None if spec in CATALOG else spec.group


def _installed_or_none(name: str) -> PluginSpec | None:
    try:
        return _installed_spec(name)
    except ConfigError:
        return None


def _group_of(kind: str) -> str:
    return next(group for group, name in GROUP_KIND.items() if name == MANIFEST_KIND[kind])


def install(
    name: str,
    *,
    url: str | None,
    commit: str | None,
    path: str | None,
    notice: Notice,
    progress: Progress,
    folder: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """``vth plugins install``: from an https git URL (``commit`` or ``HEAD``) or a folder.

    ``folder`` (``data/<name>``, ``execution/<name>``, ``broker/<name>`` or
    ``<kind>/<owner>/<name>[/<version>]`` of the repository) makes any package name valid that has a
    ``[tool.vth]`` manifest there (CCR-37-1 to CCR-37-3); ``dry_run`` shows the manifest and the
    commit and installs nothing."""
    spec = _catalog(name) or (_folder_spec(name, folder) if folder is not None else find(name))
    _refuse_frozen()
    if (url is None) == (path is None):
        raise ConfigError("give exactly one of --url and --path")
    if commit is not None and url is None:
        raise ConfigError("--commit works only with a git URL")
    if (folder is not None or dry_run) and url is None:
        raise ConfigError("--folder and --dry-run work only with a git URL")
    checked_folder = _check_folder_name(folder) if folder is not None else None
    checked_url = _check_url(url) if url is not None else None
    checked_commit = _check_commit(commit) if commit is not None else None
    source = _check_folder(path) if path is not None else None
    with contextlib.nullcontext() if dry_run else _locked():
        dist = _distribution(spec.name)
        return _build(
            "install",
            spec,
            _state(dist),
            url=checked_url,
            commit=checked_commit,
            path=source,
            folder=checked_folder,
            dry_run=dry_run,
            installed=_source(dist) if dist is not None else None,
            notice=notice,
            progress=progress,
        )


def _catalog(name: str) -> PluginSpec | None:
    wanted = _normalize(name)
    return next((spec for spec in CATALOG if spec.name == wanted), None)


def update(name: str, *, commit: str | None, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins update``: a git source again at ``HEAD`` or ``commit``; a folder rebuilt."""
    spec = _installed_spec(name)
    _refuse_frozen()
    checked_commit = _check_commit(commit) if commit is not None else None
    with _locked():
        dist = _distribution(spec.name)
        if dist is None:
            raise ConfigError(
                f"{spec.name} is not installed; run: vth plugins install {spec.name} with --url "
                "or --path"
            )
        source = _source(dist)
        if source is not None and source["kind"] == "folder" and source["editable"]:
            raise ConfigError(
                f"{spec.name} is installed in editable mode from {source['path']}; its changes "
                "apply after a restart, so there is nothing to update"
            )
        if source is None or source["kind"] == "other":
            raise ConfigError(
                f"{spec.name} was installed by hand or from a package index; install it again "
                "with --url or --path"
            )
        url: str | None = None
        folder: Path | None = None
        subfolder: str | None = None
        if source["kind"] == "git":
            url = _check_url(source["url"])
            if source.get("folder") is not None:
                subfolder = _check_folder_name(source["folder"])
        else:
            if checked_commit is not None:
                raise ConfigError("--commit works only with a git URL")
            folder = _check_folder(source["path"])
        if spec not in CATALOG and subfolder is None:
            raise ConfigError(
                f"{spec.name} was not installed with --folder; install it again with --url and "
                "--folder"
            )
        return _build(
            "update",
            spec,
            _state(dist),
            url=url,
            commit=checked_commit,
            path=folder,
            folder=subfolder,
            installed=source,
            notice=notice,
            progress=progress,
        )


def remove(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins remove``: pip uninstall, then a new process must find nothing."""
    spec = _installed_spec(name)
    _refuse_frozen()
    with _locked():
        dist = _distribution(spec.name)
        before = _state(dist)
        if dist is None:
            return _result("remove", spec, None, None, "unchanged")
        progress("resolve", 5.0, "checking pip")
        _require_pip()
        progress("install", 40.0, "removing")
        argv = [sys.executable, "-m", "pip", "uninstall", "-y", "--disable-pip-version-check"]
        _pip([*argv, spec.name], "remove", timeout=UNINSTALL_TIMEOUT, url=None, commit=None)
        progress("verify", 90.0, "checking in a new process")
        found = _check(spec.name, None, _extra(spec))[spec.name]
        if found["status"] != "not_installed":
            raise DataError(
                f"pip removed {spec.name}, but a new Python process still finds "
                f"{found['version'] or 'it'}: {found['error'] or found['status']}. Check pip's "
                "target, prefix and user settings (python -m pip config list)"
            )
        notice(f"{spec.name}: removed")
        return _result("remove", spec, before, None, "changed")


def main(argv: list[str] | None = None) -> int:
    """The check child: ``--check [--only NAME]`` (``plugin_check.child_main``)."""
    return child_main(argv)


if __name__ == "__main__":
    sys.exit(main())
