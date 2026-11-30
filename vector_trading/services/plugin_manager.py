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
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.plugin_check import _check, _source, _state, child_main
from vector_trading.services.plugin_sources import (
    _check_commit,
    _check_folder,
    _check_url,
    _clean,
    _inspect,
    _normalize,
    _require_git,
    _resolve_head,
)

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
    kind: Literal["connectors", "execution"]
    group: str
    package: str


CATALOG: tuple[PluginSpec, ...] = (
    PluginSpec(
        "vector-trading-connectors",
        "connectors",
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

PIP_VERSION_TIMEOUT = 30.0
PIP_TIMEOUT = 900.0
UNINSTALL_TIMEOUT = 120.0

Notice = Callable[[str], None]
Progress = Callable[..., None]

_LFS = "smudge filter lfs failed"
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


# ---------------------------------------------------------------------- catalog and text


def find(name: str) -> PluginSpec:
    """The catalog row of ``name`` (PEP 503-normalized); ``ConfigError`` for any other name."""
    wanted = _normalize(name)
    for spec in CATALOG:
        if spec.name == wanted:
            return spec
    known = ", ".join(spec.name for spec in CATALOG)
    raise ConfigError(f"unknown plugin package '{_clean(name, 100)}'; known: {known}")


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


def _child_env(base: Mapping[str, str]) -> dict[str, str]:
    """The environment of every git, pip and check process (Spec 37 section 7.2).

    No ``VT_*`` variable, none of the variables that override git settings or point git at
    another repository, then ``GIT_TERMINAL_PROMPT=0``, ``GIT_ATTR_SOURCE`` set to the empty
    tree and the seven git settings, which take precedence over the person's global and
    system git config. ``transfer.bundleURI=false``: a server may otherwise send a clone to
    bundles on other hosts when the person has turned bundle URIs on.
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
        (f"protocol.{GIT_PROTOCOL}.allow", "user"),
        ("http.followRedirects", "false"),
        ("filter.lfs.process", ""),
        ("filter.lfs.smudge", ""),
        ("filter.lfs.required", "true"),
        ("transfer.bundleURI", "false"),
    )
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ATTR_SOURCE"] = EMPTY_TREE
    env["GIT_CONFIG_COUNT"] = str(len(settings))
    for index, (key, value) in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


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
    try:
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


# ---------------------------------------------------------------------- list


def _item(spec: PluginSpec, check: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    dist = _distribution(spec.name)
    item: dict[str, Any] = {
        "name": spec.name,
        "kind": spec.kind,
        "group": spec.group,
        "package": spec.package,
        "installed": dist is not None,
        "version": dist.version if dist is not None else None,
        "source": _source(dist) if dist is not None else None,
        "status": "not_installed",
        "error": None,
        "provides": [],
    }
    found = check.get(spec.name)
    if dist is not None and found is not None:
        item["status"] = found["status"]
        item["error"] = found["error"]
        item["provides"] = found["provides"]
        if found["status"] == "not_installed":
            item["status"] = "broken"
            item["error"] = f"{spec.name} is installed here, but a new Python process finds none"
    return item


def list_plugins() -> dict[str, Any]:
    """``vt.plugins.list.v1``: every catalog row, checked in one new process when installed."""
    mode = _install_mode()
    changes = _changes(mode, os.name)
    if mode == "frozen_sidecar":
        items = [_frozen_item(spec) for spec in CATALOG]
        return {"install_mode": mode, "changes": changes, "cli": _cli(), "items": items}
    installed = any(_distribution(spec.name) is not None for spec in CATALOG)
    check = _check(None) if installed else {}
    items = [_item(spec, check) for spec in CATALOG]
    return {"install_mode": mode, "changes": changes, "cli": _cli(), "items": items}


def _frozen_item(spec: PluginSpec) -> dict[str, Any]:
    """A frozen build runs no check child, so every item reads as not installed."""
    return {
        "name": spec.name,
        "kind": spec.kind,
        "group": spec.group,
        "package": spec.package,
        "installed": False,
        "version": None,
        "source": None,
        "status": "not_installed",
        "error": None,
        "provides": [],
    }


# ---------------------------------------------------------------------- pip


def _require_pip() -> None:
    done = _run([sys.executable, "-m", "pip", "--version"], timeout=PIP_VERSION_TIMEOUT)
    if done.returncode != 0:
        raise ConfigError(
            f"this Python environment has no pip ({sys.executable}); add pip to it first"
        )


def _pip(
    argv: list[str], step: str, *, timeout: float, url: str | None, commit: str | None
) -> None:
    # pip's clone checks out the default branch, then the commit: both read the commit's
    # attributes, which vth judged, never the default branch's
    pinned = {"GIT_ATTR_SOURCE": commit} if url is not None and commit is not None else None
    done = _run(argv, timeout=timeout, extra_env=pinned)
    if done.returncode == 0:
        return
    text = f"{done.stdout or ''}\n{done.stderr or ''}"
    if url is not None and _LFS in text:
        raise DataError(
            f"{url} uses Git LFS at {commit} or on its default branch, which pip checks out "
            "first; vth plugins does not download Git LFS files"
        )
    lines = [line for line in (done.stderr or done.stdout or "").splitlines() if line.strip()]
    tail = _clean("\n".join(lines[-5:]).replace("\n", " | "), 1000)
    raise DataError(f"pip failed ({step}): {tail or f'exit code {done.returncode}'}")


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
) -> dict[str, Any]:
    return {
        "action": action,
        "name": spec.name,
        "before": before,
        "after": after,
        "status": status,
        "error": error,
        "restart_required": status == "changed",
    }


def _build(
    action: str,
    spec: PluginSpec,
    before: dict[str, Any] | None,
    *,
    url: str | None,
    commit: str | None,
    path: Path | None,
    installed: dict[str, Any] | None,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """Steps 2 to 8 of a change for a URL (with ``commit`` or ``HEAD``) or a folder."""
    progress("resolve", 5.0, "checking git and pip")
    if url is not None:
        _require_git(url)
        commit = commit or _resolve_head(url)
        source = installed or {}
        if (
            source.get("kind") == "git"
            and source.get("url") == url
            and source.get("commit") == commit
            and _check(spec.name)[spec.name]["status"] == "ok"
        ):
            return _result(action, spec, before, before, "unchanged")
    _require_pip()
    progress("inspect", 15.0, "reading the source")
    _inspect(spec, url=url, commit=commit, path=path)
    if url is not None:
        notice(f"{spec.name}: {url} at {commit}")
        # ``^0`` names the commit object: no branch or tag can be called that, so pip cannot
        # resolve it to a ref the host named like the commit (pip prefers such refs).
        requirement = f"{spec.name} @ git+{url}@{commit}^0"
    else:
        notice(f"{spec.name}: folder {path}")
        requirement = str(path)
    pip = [sys.executable, "-m", "pip", "install", "--no-deps", "--no-input"]
    pip.append("--disable-pip-version-check")
    with tempfile.TemporaryDirectory(prefix="vth-plugin-") as tmp:
        stage = Path(tmp) / "stage"
        progress("stage", 30.0, "building into a stage")
        staging = [*pip, "--target", str(stage), requirement]
        _pip(staging, "stage", timeout=PIP_TIMEOUT, url=url, commit=commit)
        problem, version = _stage_problem(spec, stage)
        if problem is not None:
            return _result(action, spec, before, before, "check_failed", problem)
        progress("check", 55.0, "checking the stage in a new process")
        staged = _check(spec.name, stage)[spec.name]
        if staged["status"] != "ok":
            error = staged["error"] or f"the staged {spec.name} is {staged['status']}"
            return _result(action, spec, before, before, "check_failed", error)
        if staged["version"] != version or staged["commit"] != commit:
            error = (
                f"the check found {spec.name} {staged['version']} at {staged['commit']}, "
                f"not the staged {version} at {commit}"
            )
            return _result(action, spec, before, before, "check_failed", _clean(error))
    progress("install", 70.0, "installing")
    installing = [*pip, "--force-reinstall", requirement]
    _pip(installing, "install", timeout=PIP_TIMEOUT, url=url, commit=commit)
    progress("verify", 90.0, "checking the install in a new process")
    found = _check(spec.name)[spec.name]
    if found["status"] != "ok" or found["version"] != version or found["commit"] != commit:
        error = found["error"] or (
            f"it reports {found['status']} {found['version']} at {found['commit']}, "
            f"not {version} at {commit}"
        )
        raise DataError(
            f"{spec.name} {found['version'] or version} is installed, but a new Python process "
            f"does not load it: {error}. Check pip's target, prefix and user settings "
            f"(python -m pip config list), or run: vth plugins remove {spec.name}"
        )
    return _result(action, spec, before, {"version": version, "commit": commit}, "changed")


def install(
    name: str,
    *,
    url: str | None,
    commit: str | None,
    path: str | None,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """``vth plugins install``: from an https git URL (``commit`` or ``HEAD``) or a folder."""
    spec = find(name)
    _refuse_frozen()
    if (url is None) == (path is None):
        raise ConfigError("give exactly one of --url and --path")
    if commit is not None and url is None:
        raise ConfigError("--commit works only with a git URL")
    checked_url = _check_url(url) if url is not None else None
    checked_commit = _check_commit(commit) if commit is not None else None
    folder = _check_folder(path) if path is not None else None
    with _locked():
        dist = _distribution(spec.name)
        return _build(
            "install",
            spec,
            _state(dist),
            url=checked_url,
            commit=checked_commit,
            path=folder,
            installed=_source(dist) if dist is not None else None,
            notice=notice,
            progress=progress,
        )


def update(name: str, *, commit: str | None, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins update``: a git source again at ``HEAD`` or ``commit``; a folder rebuilt."""
    spec = find(name)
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
        if source["kind"] == "git":
            url = _check_url(source["url"])
        else:
            if checked_commit is not None:
                raise ConfigError("--commit works only with a git URL")
            folder = _check_folder(source["path"])
        return _build(
            "update",
            spec,
            _state(dist),
            url=url,
            commit=checked_commit,
            path=folder,
            installed=source,
            notice=notice,
            progress=progress,
        )


def remove(name: str, *, notice: Notice, progress: Progress) -> dict[str, Any]:
    """``vth plugins remove``: pip uninstall, then a new process must find nothing."""
    spec = find(name)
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
        found = _check(spec.name)[spec.name]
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
