"""The source rules of ``vth plugins`` (Spec 37 sections 4 and 7.4): the URL, commit and folder
rules, the build and submodule rules, and the git steps that read a source before pip runs.

Every process goes through ``plugin_manager._run``, looked up at call time, so the environment
rule applies and tests replace that one function.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from vector_trading.errors import ConfigError, DataError

if TYPE_CHECKING:
    from vector_trading.services.plugin_manager import PluginSpec

GIT_TIMEOUT = 30.0
FETCH_TIMEOUT = 300.0
MIN_GIT = (2, 31)
MIN_SETUPTOOLS = 77
ERROR_LIMIT = 500

_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)+/?")
_HOST_LABEL = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_GIT_VERSION = re.compile(r"git version (\d+)\.(\d+)")
_REDIRECT = re.compile(r"returned error: 3\d\d\b")
_REQUIRES = re.compile(
    r"\s*setuptools\s*>=\s*(?P<low>\d+(?:\.\d+)*)\s*(?:,\s*<\s*\d+(?:\.\d+)*\s*)?",
    re.ASCII,
)
_BACKEND = "setuptools.build_meta"
_USERINFO = re.compile(r"(?<=://)[^/@\s]*@")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
#: Characters pip reads as a marker, an extra, a URL fragment or a direct reference in a path.
_PATH_SPECIAL = re.compile(r"[;\[\]#@\x00-\x1f\x7f]")


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _run(argv: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    result: subprocess.CompletedProcess[str] = _pm()._run(argv, timeout=timeout)
    return result


def _normalize(name: str) -> str:
    """PEP 503 name normalization."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _clean(text: str, limit: int = ERROR_LIMIT) -> str:
    """Text from git, pip or a package, made safe to show: no control characters, no URL
    user or password, bounded."""
    return _USERINFO.sub("", _CONTROL.sub(" ", text)).strip()[:limit]


# ---------------------------------------------------------------------- what the person typed


def _check_url(url: str) -> str:
    """The typed URL without a trailing ``/``; ``ConfigError`` unless it is a plain https URL."""
    bad = ConfigError(
        "--url must look like https://host/owner/repo: no user, password, query, fragment or spaces"
    )
    if len(url) > 2048 or not _URL.fullmatch(url):
        raise bad
    cleaned = url[:-1] if url.endswith("/") else url
    host, _, path = cleaned[len("https://") :].partition("/")
    if not all(_HOST_LABEL.fullmatch(label) for label in host.partition(":")[0].split(".")):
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


# ---------------------------------------------------------------------- the build rule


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


def _submodules(source: str) -> ConfigError:
    return ConfigError(
        f"{source} uses git submodules; vth plugins installs only repositories without them, "
        "because a submodule can fetch from other hosts"
    )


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


# ---------------------------------------------------------------------- git


def _git_failed(url: str, done: subprocess.CompletedProcess[str]) -> DataError:
    if _REDIRECT.search(f"{done.stderr or ''}\n{done.stdout or ''}"):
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
    for record in filter(None, text.split("\0")):
        meta, _, path = record.partition("\t")
        submodule = submodule or meta.split(" ")[0] == "160000"
        root.add(path.split("/")[0])
    return root, submodule


def _inspect(spec: PluginSpec, *, url: str | None, commit: str | None, path: Path | None) -> None:
    """Read the source before pip runs (step 3); raises the refusals of section 10."""
    if path is not None:
        pyproject = path / "pyproject.toml"
        if not pyproject.is_file():
            raise ConfigError(f"{path} has no pyproject.toml")
        text = pyproject.read_text(encoding="utf-8", errors="replace")
        _check_pyproject(spec, str(path), text, {entry.name for entry in path.iterdir()})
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
        done = _run(["git", "-C", look, "show", f"{commit}:pyproject.toml"], timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        _check_pyproject(spec, source, done.stdout or "", root)
