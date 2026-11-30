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

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlsplit, urlunsplit

from vector_trading.errors import ConfigError, DataError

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

GIT_TIMEOUT = 30.0
FETCH_TIMEOUT = 300.0
PIP_VERSION_TIMEOUT = 30.0
PIP_TIMEOUT = 900.0
UNINSTALL_TIMEOUT = 120.0
CHECK_TIMEOUT = 60.0
MIN_GIT = (2, 31)
MIN_SETUPTOOLS = 77
ERROR_LIMIT = 500

Notice = Callable[[str], None]
Progress = Callable[..., None]

_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)+/?")
_HOST_LABEL = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_GIT_VERSION = re.compile(r"git version (\d+)\.(\d+)")
_REDIRECT = re.compile(r"returned error: 3\d\d\b")
_LFS = "smudge filter lfs failed"
_REQUIRES = re.compile(
    r"\s*setuptools\s*>=\s*(?P<low>\d+(?:\.\d+)*)\s*(?:,\s*<\s*\d+(?:\.\d+)*\s*)?",
    re.ASCII,
)
_BACKEND = "setuptools.build_meta"
_USERINFO = re.compile(r"(?<=://)[^/@\s]*@")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_GIT_CONFIG_VARIABLE = re.compile(r"GIT_CONFIG_(?:COUNT|KEY_\d+|VALUE_\d+)")
#: Caller variables that would undo or break the git settings.
_DROPPED = frozenset({"GIT_ALLOW_PROTOCOL", "GIT_CONFIG_PARAMETERS", "GIT_PROTOCOL_FROM_USER"})
#: Characters pip reads as a marker, an extra, a URL fragment or a direct reference in a path.
_PATH_SPECIAL = re.compile(r"[;\[\]#@\x00-\x1f\x7f]")


# ---------------------------------------------------------------------- catalog and text


def _normalize(name: str) -> str:
    """PEP 503 name normalization."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _clean(text: str, limit: int = ERROR_LIMIT) -> str:
    """Text from git, pip or a package, made safe to show: no control characters, no URL
    user or password, bounded."""
    return _USERINFO.sub("", _CONTROL.sub(" ", text)).strip()[:limit]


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

    No ``VT_*`` variable, none of the variables that override git settings, then
    ``GIT_TERMINAL_PROMPT=0`` and the six git settings, which take precedence over the
    person's global and system git config.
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
    )
    env["GIT_TERMINAL_PROMPT"] = "0"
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


def _strip_url(url: str) -> str:
    """``url`` without a user or password."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return _clean(url)
    netloc = parts.netloc.rpartition("@")[2]
    return _clean(urlunsplit(parts._replace(netloc=netloc)))


def _direct_url(dist: metadata.Distribution) -> dict[str, Any] | None:
    try:
        text = dist.read_text("direct_url.json")
        document = json.loads(text) if text else None
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _source(dist: metadata.Distribution) -> dict[str, Any] | None:
    """The ``source`` of a ``vt.plugins.list.v1`` item, from ``direct_url.json``."""
    document = _direct_url(dist)
    if document is None:
        return None
    url = document.get("url")
    url = url if isinstance(url, str) else ""
    vcs = document.get("vcs_info")
    if isinstance(vcs, dict):
        commit = vcs.get("commit_id")
        return {
            "kind": "git",
            "url": _strip_url(url),
            "commit": commit if isinstance(commit, str) else None,
        }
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


# ---------------------------------------------------------------------- the check child


def _error_text(error: BaseException) -> str:
    return _clean(f"{type(error).__name__}: {error}")


def _entries(dist: metadata.Distribution, group: str) -> list[metadata.EntryPoint]:
    return sorted(
        (entry for entry in dist.entry_points if entry.group == group),
        key=lambda entry: entry.name,
    )


def _connector_provides(entries: list[metadata.EntryPoint]) -> list[str]:
    from vector_trading.connectors import registry

    registry.clear()
    try:
        classes = []
        for entry in entries:
            classes.extend(registry.register_all(entry.load()))
        provides = sorted(
            {
                f"{cls.id}:{environment.value}"
                for cls in classes
                for environment in cls.capabilities.environments
            }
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


def _check_item(spec: PluginSpec) -> dict[str, Any]:
    """One item as a new process sees it: status, version, commit, provides and error."""
    item: dict[str, Any] = {
        "name": spec.name,
        "status": "not_installed",
        "version": None,
        "commit": None,
        "provides": [],
        "error": None,
    }
    dist = _distribution(spec.name)
    if dist is None:
        return item
    state = _state(dist) or {}
    item["version"] = state.get("version")
    item["commit"] = state.get("commit")
    entries = _entries(dist, spec.group)
    if not entries:
        item["status"] = "broken"
        item["error"] = f"{spec.name} declares no entry point in {spec.group}"
        return item
    try:
        if spec.kind == "connectors":
            item["provides"] = _connector_provides(entries)
        else:
            item["provides"] = _algo_provides(spec)
    except (Exception, SystemExit) as error:
        item["status"] = "broken"
        item["error"] = _error_text(error)
        item["provides"] = []
        return item
    item["status"] = "ok"
    return item


def _report(names: list[str]) -> list[dict[str, Any]]:
    """The check of every named catalog row, with plugin output kept off stdout."""
    specs = [find(name) for name in names]
    with contextlib.redirect_stdout(sys.stderr):
        return [_check_item(spec) for spec in specs]


@contextlib.contextmanager
def _stdout_to_stderr() -> Iterator[None]:
    """Send file descriptor 1 to stderr while plugin code runs, so only the report is stdout."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def main(argv: list[str] | None = None) -> int:
    """``--check [--only NAME]``: print the items as one JSON list on the last stdout line."""
    parser = argparse.ArgumentParser(prog="plugin_manager", add_help=False)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--only")
    args = parser.parse_args(argv)
    if not args.check:
        return 2
    names = [args.only] if args.only else [spec.name for spec in CATALOG]
    with _stdout_to_stderr():
        items = _report(names)
    sys.stdout.write(json.dumps(items, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0


def _broken(names: list[str], message: str) -> dict[str, dict[str, Any]]:
    return {
        name: {
            "name": name,
            "status": "broken",
            "version": None,
            "commit": None,
            "provides": [],
            "error": message,
        }
        for name in names
    }


def _valid_item(item: object, name: str) -> bool:
    if not isinstance(item, dict) or item.get("name") != name:
        return False
    if item.get("status") not in ("ok", "broken", "not_installed"):
        return False
    for key in ("version", "commit", "error"):
        if item.get(key) is not None and not isinstance(item.get(key), str):
            return False
    provides = item.get("provides")
    return isinstance(provides, list) and all(isinstance(value, str) for value in provides)


def _parse_report(stdout: str, names: list[str]) -> dict[str, dict[str, Any]]:
    lines = [line for line in stdout.splitlines() if line.strip()]
    try:
        found = json.loads(lines[-1]) if lines else None
    except ValueError:
        found = None
    if not isinstance(found, list) or len(found) != len(names):
        return _broken(names, "the check printed no report")
    if not all(_valid_item(item, name) for item, name in zip(found, names, strict=True)):
        return _broken(names, "the check printed no report")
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
    names = [only] if only else [spec.name for spec in CATALOG]
    argv = [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    if only:
        argv += ["--only", only]
    extra: dict[str, str] = {}
    if stage is not None:
        rest = os.environ.get("PYTHONPATH", "")
        extra["PYTHONPATH"] = os.pathsep.join([str(stage), rest]) if rest else str(stage)
    with tempfile.TemporaryDirectory(prefix="vth-plugin-check-") as empty:
        try:
            done = _run(argv, timeout=CHECK_TIMEOUT, cwd=Path(empty), extra_env=extra)
        except DataError as error:
            if "took longer than" in str(error):
                return _broken(names, f"the check took longer than {CHECK_TIMEOUT:.0f} s")
            return _broken(names, _clean(str(error)))
    return _parse_report(done.stdout or "", names)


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


# ---------------------------------------------------------------------- source rules


def _check_url(url: str) -> str:
    """The typed URL without a trailing ``/``; ``ConfigError`` unless it is a plain https URL."""
    bad = ConfigError(
        "--url must look like https://host/owner/repo: no user, password, query, fragment or spaces"
    )
    if len(url) > 2048 or not _URL.fullmatch(url):
        raise bad
    cleaned = url[:-1] if url.endswith("/") else url
    rest = cleaned[len("https://") :]
    host, _, path = rest.partition("/")
    hostname = host.partition(":")[0]
    if not all(_HOST_LABEL.fullmatch(label) for label in hostname.split(".")):
        raise bad
    if any(segment in ("", ".", "..") for segment in path.split("/")):
        raise bad
    return cleaned


def _check_commit(commit: str) -> str:
    if not _COMMIT.fullmatch(commit):
        raise ConfigError("--commit must be a full 40-character lowercase commit hash")
    return commit


def _check_folder(path: str) -> Path:
    folder = Path(os.path.abspath(path))
    if _PATH_SPECIAL.search(str(folder)) or not folder.is_dir():
        raise ConfigError(f"{_clean(str(folder), 300)} is not a folder")
    return folder


def _build_rule(source: str, data: Mapping[str, Any], root: set[str]) -> None:
    """Refuse any build but setuptools alone (Spec 37 section 7.4)."""

    def refuse(found: str) -> ConfigError:
        return ConfigError(
            f'{source} must build with setuptools alone: requires = ["setuptools>=77"] '
            '(an upper bound may follow), build-backend = "setuptools.build_meta", no '
            f"backend-path, no setup.py or setup.cfg; found {_clean(found, 200)}"
        )

    for name in ("setup.py", "setup.cfg"):
        if name in root:
            raise refuse(name)
    system = data.get("build-system")
    if not isinstance(system, dict):
        raise refuse("no [build-system]")
    requires = system.get("requires")
    if not isinstance(requires, list) or len(requires) != 1 or not isinstance(requires[0], str):
        raise refuse(f"requires = {json.dumps(requires)}")
    match = _REQUIRES.fullmatch(requires[0])
    if match is None or int(match["low"].split(".")[0]) < MIN_SETUPTOOLS:
        raise refuse(f"requires = {json.dumps(requires)}")
    backend = system.get("build-backend")
    if backend != _BACKEND:
        raise refuse(f"build-backend = {json.dumps(backend)}")
    if "backend-path" in system:
        raise refuse("backend-path")


def _check_pyproject(spec: PluginSpec, source: str, text: str, root: set[str]) -> None:
    """The submodule rule, the build rule and the ``[project].name`` rule."""
    if ".gitmodules" in root:
        raise _submodules(source)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        data = {}
    _build_rule(source, data, root)
    project = data.get("project")
    found = project.get("name") if isinstance(project, dict) else None
    found = found if isinstance(found, str) else ""
    if _normalize(found) != spec.name:
        raise ConfigError(f"{source} holds the package '{_clean(found, 100)}', not {spec.name}")


def _submodules(source: str) -> ConfigError:
    return ConfigError(
        f"{source} uses git submodules; vth plugins installs only repositories without them, "
        "because a submodule can fetch from other hosts"
    )


# ---------------------------------------------------------------------- git


def _git_failed(url: str, done: subprocess.CompletedProcess[str]) -> DataError:
    text = f"{done.stderr or ''}\n{done.stdout or ''}"
    if _REDIRECT.search(text):
        return DataError(
            f"{url} redirects; vth plugins does not follow redirects, so type the URL it "
            "redirects to"
        )
    lines = [line for line in (done.stderr or "").splitlines() if line.strip()]
    last = _clean(lines[-1], 300) if lines else f"exit code {done.returncode}"
    return DataError(
        f"git could not read {url}: {last}. Check the URL and your git sign-in for that host."
    )


def _require_git(url: str) -> None:
    """git 2.31 or newer, and no git setting that rewrites ``url``."""
    done = _run(["git", "--version"], timeout=GIT_TIMEOUT)
    first = (done.stdout or "").strip().splitlines()
    shown = _clean(first[0], 100) if first else "nothing"
    match = _GIT_VERSION.match(first[0]) if first and done.returncode == 0 else None
    if match is None or (int(match[1]), int(match[2])) < MIN_GIT:
        raise ConfigError(f"vth plugins needs git 2.31 or newer; found {shown}")
    done = _run(["git", "ls-remote", "--get-url", url], timeout=GIT_TIMEOUT)
    answer = (done.stdout or "").strip()
    if done.returncode != 0 or answer != url:
        raise ConfigError(
            f"your git settings rewrite {url} to {_clean(answer, 300) or 'nothing'}; vth plugins "
            "fetches only the URL you type, so type that URL or remove the rewrite"
        )


def _resolve_head(url: str) -> str:
    done = _run(["git", "ls-remote", "--exit-code", url, "HEAD"], timeout=GIT_TIMEOUT)
    if done.returncode != 0:
        raise _git_failed(url, done)
    for line in (done.stdout or "").splitlines():
        sha, _, ref = line.partition("\t")
        if ref.strip() == "HEAD" and _COMMIT.fullmatch(sha.strip()):
            return sha.strip()
    raise DataError(
        f"git could not read {url}: it named no default branch head. Check the URL and your "
        "git sign-in for that host."
    )


def _tree(text: str) -> tuple[set[str], bool]:
    """The root names of ``ls-tree -r -z`` output, and whether any entry is a submodule."""
    root: set[str] = set()
    submodule = False
    for record in text.split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        if meta.split(" ")[0] == "160000":
            submodule = True
        root.add(path.split("/")[0])
    return root, submodule


def _inspect(spec: PluginSpec, *, url: str | None, commit: str | None, path: Path | None) -> None:
    """Read the source before pip runs (step 3); raises the refusals of section 10."""
    if path is not None:
        source = str(path)
        root = {entry.name for entry in path.iterdir()}
        pyproject = path / "pyproject.toml"
        if not pyproject.is_file():
            raise ConfigError(f"{source} has no pyproject.toml")
        text = pyproject.read_text(encoding="utf-8", errors="replace")
        _check_pyproject(spec, source, text, root)
        return
    if url is None or commit is None:
        raise ConfigError("give exactly one of --url and --path")
    source = f"{url} at {commit}"
    with tempfile.TemporaryDirectory(prefix="vth-plugin-look-") as tmp:
        look = str(Path(tmp) / "look")
        clone = ["git", "clone", "--filter=blob:none", "--no-checkout", "--quiet", url, look]
        done = _run(clone, timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        exists = ["git", "-C", look, "cat-file", "-e", f"{commit}^{{commit}}"]
        if _run(exists, timeout=FETCH_TIMEOUT).returncode != 0:
            fetch = ["git", "-C", look, "fetch", "--quiet", "--filter=blob:none", "origin", commit]
            done = _run(fetch, timeout=FETCH_TIMEOUT)
            if done.returncode != 0 and _REDIRECT.search(done.stderr or ""):
                raise _git_failed(url, done)
            if _run(exists, timeout=FETCH_TIMEOUT).returncode != 0:
                raise DataError(f"{url} has no commit {commit}")
        listing = ["git", "-C", look, "ls-tree", "-r", "--full-tree", "-z", commit]
        done = _run(listing, timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        root, submodule = _tree(done.stdout or "")
        if submodule:
            raise _submodules(source)
        if "pyproject.toml" not in root:
            raise ConfigError(f"{source} has no pyproject.toml")
        show = ["git", "-C", look, "show", f"{commit}:pyproject.toml"]
        done = _run(show, timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        _check_pyproject(spec, source, done.stdout or "", root)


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
    done = _run(argv, timeout=timeout)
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
        requirement = f"{spec.name} @ git+{url}@{commit}"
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


if __name__ == "__main__":
    sys.exit(main())
