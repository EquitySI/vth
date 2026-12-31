"""The source rules of ``vth plugins`` (Spec 37 sections 4 and 7.4): the URL, commit and folder
rules, the build and submodule rules, and the git steps that read a source before pip runs.

Every process goes through ``plugin_manager._run``, looked up at call time, so the environment
rule applies and tests replace that one function.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.plugin_sources.compiled import folder_names, refuse_compiled
from vector_trading.services.plugin_sources.network import lost

if TYPE_CHECKING:
    from vector_trading.extensions.manifest import PackageManifest
    from vector_trading.services.plugin_manager import PluginSpec

GIT_TIMEOUT = 30.0
FETCH_TIMEOUT = 300.0
#: The oldest git run with GIT_ATTR_SOURCE here (added as --attr-source in 2.41).
MIN_GIT = (2, 43)
MIN_SETUPTOOLS = 77
ERROR_LIMIT = 500

_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)+/?")
_HOST_LABEL = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?")
_COMMIT = re.compile(r"[0-9a-f]{40}")
#: ``--folder`` (Spec 37 section 4, CCR-37-2 and CCR-37-14). A version 1 repository: a
#: namespaced package's folder is its id (``data/kimnt93.ppo``);
#: ``extensions.contracts.NAMESPACED_FOLDER_PATTERN`` is the same. A repository by kind: the
#: entry folder ``<kind>/<owner>/<name>`` or a version folder below it
#: (``extensions.contracts.KIND_FOLDER_PATTERN``).
_FOLDER = re.compile(r"(data|execution|broker)/[a-z0-9][a-z0-9.-]*")
#: The kind of package each top folder of a community repository holds (Spec 41 section 5.3):
#: the version 1 folder names and the version 2 kind names.
_FOLDER_KIND = {
    "data": "dataset", "execution": "execution", "broker": "connector",
    "connector": "connector", "dataset": "dataset", "harness": "harness",
}  # fmt: skip
_GIT_VERSION = re.compile(r"git version (\d+)\.(\d+)")
_REDIRECT = re.compile(r"returned error: 3\d\d\b")
#: Spaces and tabs only, as pip's requirement parser allows: no line end can hide in a value.
_REQUIRES = re.compile(
    r"[ \t]*setuptools[ \t]*>=[ \t]*(?P<low>\d+(?:\.\d+)*)[ \t]*"
    r"(?:,[ \t]*<[ \t]*\d+(?:\.\d+)*[ \t]*)?",
    re.ASCII,
)
_BACKEND = "setuptools.build_meta"
_USERINFO = re.compile(r"(?<=://)[^/@\s]*@")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
#: Characters pip reads as a marker, an extra, a URL fragment or a direct reference in a path.
_PATH_SPECIAL = re.compile(r"[;\[\]#@\x00-\x1f\x7f]")
#: Code points HFS+ ignores in names (as git's ``is_hfs_dotgit`` does).
_HFS_IGNORED = re.compile("[\u200c-\u200f\u202a-\u202e\u206a-\u206f\ufeff]")
#: The tree modes of a plain file; anything else (a link, a folder, a submodule) is not one.
_REGULAR = ("100644", "100755")
_KINDS = {"120000": "a symbolic link", "040000": "a folder", "160000": "a submodule"}
#: The git attributes that change a file's text on checkout (``text``/``eol`` only change line
#: ends, which the pyproject check covers by reading both forms).
_CONTENT_ATTRIBUTES = ("ident", "working-tree-encoding", "filter")
#: An LFS line of a .gitattributes file, the attribute git-lfs writes.
_LFS_ATTRIBUTE = re.compile(r"(?<![\w.-])filter=lfs(?![\w.-])")


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _run(
    argv: list[str], *, timeout: float, extra_env: Mapping[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    if extra_env is None:  # the call is as plain as before: tests replace ``plugin_manager._run``
        result: subprocess.CompletedProcess[str] = _pm()._run(argv, timeout=timeout)
    else:
        result = _pm()._run(argv, timeout=timeout, extra_env=extra_env)
    return result


def _normalize(name: str) -> str:
    """PEP 503 name normalization."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _clean(text: str, limit: int = ERROR_LIMIT) -> str:
    """Text from git, pip or a package, made safe to show: no control characters, no URL
    user or password, bounded."""
    return _USERINFO.sub("", _CONTROL.sub(" ", text)).strip()[:limit]


def _fold(name: str) -> str:
    """``name`` as a case- and normalization-insensitive disk (macOS) compares it."""
    return unicodedata.normalize("NFKC", _HFS_IGNORED.sub("", name)).casefold()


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


def _check_folder_name(folder: str) -> str:
    """``--folder``: ``data/<name>``, ``execution/<name>`` or ``broker/<name>``, where a
    ``<name>`` with a dot is a package id (``kimnt93.ppo``); or the folder of an entry or of one
    of its versions, ``<kind>/<owner>/<name>[/<version>]``, of a ``connector``, ``dataset`` or
    ``execution``."""
    from vector_trading.extensions.contracts import KIND_FOLDER_PATTERN

    bad = ConfigError(
        "--folder must look like data/<name>, execution/<name>, broker/<name> or "
        "<kind>/<owner>/<name>/<version>"
    )
    if len(folder) > 100:
        raise bad
    if re.fullmatch(KIND_FOLDER_PATTERN, folder):
        return folder
    if not _FOLDER.fullmatch(folder):
        raise bad
    name = folder.partition("/")[2]
    if "." in name and namespaced_id(name) is None:
        raise bad
    return folder


def namespaced_id(name: str) -> tuple[str, str] | None:
    """``(owner, slug)`` when ``name`` is the id of a namespaced package (``kimnt93.ppo`` or
    ``kimnt93/ppo``, CCR-37-14); ``None`` for a legacy or any other name."""
    from vector_trading.extensions import ids

    if "." not in name and "/" not in name:
        return None
    try:
        owner, slug = ids.parse_python_id(name, maintainer=True)
    except ConfigError:
        return None
    if ids.legacy_package(name) is not None or name.replace("/", ".", 1) != f"{owner}.{slug}":
        return None
    return owner, slug


def _check_folder(path: str) -> Path:
    folder = Path(os.path.abspath(path))
    if _PATH_SPECIAL.search(str(folder)) or not folder.is_dir():
        raise ConfigError(f"{_clean(str(folder), 300)} is not a folder")
    return folder


# ---------------------------------------------------------------------- the build rule


def _refuse_build(source: str, found: str) -> ConfigError:
    return ConfigError(
        f'{source} must build with setuptools alone: requires = ["setuptools>=77"] '
        '(an upper bound may follow), build-backend = "setuptools.build_meta", no '
        f"backend-path, no setup.py or setup.cfg; found {_clean(found, 200)}"
    )


def _build_rule(source: str, data: Mapping[str, Any]) -> None:
    """Refuse any build but setuptools alone (Spec 37 section 7.4)."""
    system = data.get("build-system")
    if not isinstance(system, dict):
        raise _refuse_build(source, "no [build-system]")
    requires = system.get("requires")
    if not isinstance(requires, list) or len(requires) != 1 or not isinstance(requires[0], str):
        raise _refuse_build(source, f"requires = {json.dumps(requires)}")
    match = _REQUIRES.fullmatch(requires[0])
    if match is None or int(match["low"].split(".")[0]) < MIN_SETUPTOOLS:
        raise _refuse_build(source, f"requires = {json.dumps(requires)}")
    backend = system.get("build-backend")
    if backend != _BACKEND:
        raise _refuse_build(source, f"build-backend = {json.dumps(backend)}")
    if "backend-path" in system:
        raise _refuse_build(source, "backend-path")


def _submodules(source: str) -> ConfigError:
    return ConfigError(
        f"{source} uses git submodules; vth plugins installs only repositories without them, "
        "because a submodule can fetch from other hosts"
    )


def _check_root(source: str, root: Mapping[str, str]) -> None:
    """The top-level entries (name to tree mode) as any disk sees them, macOS's included:
    no submodule file, no setup file in any case, and one plain ``pyproject.toml``."""
    for name in sorted(root):
        if _fold(name) == ".gitmodules":
            raise _submodules(source)
        if _fold(name) in ("setup.py", "setup.cfg"):
            raise _refuse_build(source, name)
    names = [name for name in sorted(root) if _fold(name) == "pyproject.toml"]
    if not names:
        raise ConfigError(f"{source} has no pyproject.toml")
    odd = [name for name in names if name != "pyproject.toml"]
    if odd:
        raise _refuse_build(
            source, f"{odd[0]} as well as pyproject.toml" if len(names) > 1 else odd[0]
        )
    mode = root["pyproject.toml"]
    if mode not in _REGULAR:
        raise _refuse_build(source, f"pyproject.toml as {_KINDS.get(mode, 'a special file')}")


class NameMismatch(ConfigError):  # type: ignore[misc]
    """``[project].name`` is not the package's name (a namespaced package: not its id)."""


def _check_pyproject(spec: PluginSpec, source: str, text: str) -> str | None:
    """The build rule and the ``[project].name`` rule; returns the static ``[project].version``.
    A namespaced package's name is its id exactly (CCR-37-14). git's line-end conversion on
    checkout cannot change what they read: tomllib reads LF and CRLF alike, and no accepted
    value can hold a line end."""
    import tomllib  # a command that only names a tier reads no TOML

    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        data = {}
    _build_rule(source, data)
    project = data.get("project")
    found = project.get("name") if isinstance(project, dict) else None
    found = found if isinstance(found, str) else ""
    if namespaced_id(spec.name) is not None and found != spec.name:
        raise NameMismatch(
            f"{source}: [project].name must be the id {spec.name}; found '{_clean(found, 100)}'"
        )
    if _normalize(found) != _normalize(spec.name):
        raise NameMismatch(f"{source} holds the package '{_clean(found, 100)}', not {spec.name}")
    version = project.get("version") if isinstance(project, dict) else None
    return _clean(version, 64) if isinstance(version, str) else None


@dataclass(frozen=True)
class Inspected:
    """What the inspect read of a source: the manifest (a folder install) and the version."""

    manifest: PackageManifest | None = None
    version: str | None = None


def _manifest(source: str, folder: str, kind: str | None, text: str) -> PackageManifest:
    """The reviewed ``[tool.vth]`` of ``<folder>/pyproject.toml`` (CCR-37-3); ``kind`` is the
    kind of the catalog row it must match, if any. Only a repository of many plugins says the
    kind of a package by its top folder."""
    from vector_trading.extensions.manifest import parse_package_manifest

    try:
        manifest = parse_package_manifest(text)
    except ConfigError as error:
        raise ConfigError(
            f"{source} has no valid [tool.vth] manifest: {_clean(str(error), 300)}"
        ) from None
    held = _FOLDER_KIND.get(folder.partition("/")[0], manifest.kind)
    if manifest.kind != held or (kind is not None and manifest.kind != kind):
        raise ConfigError(
            f"{source} is in {folder}, which holds {kind or held} packages, but its manifest "
            f"says {manifest.kind}"
        )
    return manifest


# ---------------------------------------------------------------------- git


def _git_failed(url: str, done: subprocess.CompletedProcess[str]) -> DataError:
    if _REDIRECT.search(f"{done.stderr or ''}\n{done.stdout or ''}"):
        return DataError(
            f"{url} redirects; vth plugins does not follow redirects, so type the URL it "
            "redirects to"
        )
    lines = [line for line in (done.stderr or "").splitlines() if line.strip()]
    last = _clean(lines[-1], 300) if lines else f"exit code {done.returncode}"
    return lost(done.stderr or "", url) or DataError(
        f"git could not read {url}: {last}. Check the URL and your git sign-in for that host."
    )


def _require_git(url: str) -> None:
    """git ``MIN_GIT`` or newer, and no git setting that rewrites ``url``."""
    done = _run(["git", "--version"], timeout=GIT_TIMEOUT)
    first = (done.stdout or "").strip().splitlines()
    shown = _clean(first[0], 100) if first else "nothing"
    match = _GIT_VERSION.match(first[0]) if first and done.returncode == 0 else None
    if match is None or (int(match[1]), int(match[2])) < MIN_GIT:
        needed = ".".join(map(str, MIN_GIT))
        raise ConfigError(f"vth plugins needs git {needed} or newer; found {shown}")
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


@dataclass
class _Tree:
    """What ``ls-tree -r -z`` shows of a commit."""

    root: dict[str, str] = field(default_factory=dict)  # top-level name -> tree mode
    blobs: dict[str, str] = field(default_factory=dict)  # top-level file -> blob id
    attributes: list[str] = field(default_factory=list)  # blob ids of .gitattributes files
    submodule: bool = False
    gitmodules: bool = False  # a .gitmodules at any depth
    above: str | None = None  # the folder, or a folder above it, is no folder (its mode)
    links: list[str] = field(default_factory=list)  # symbolic links under the folder
    names: list[str] = field(default_factory=list)  # every file under the folder
    oids: dict[str, str] = field(default_factory=dict)  # the same files -> blob id


def _tree(text: str, folder: str | None = None) -> _Tree:
    """``root`` and ``blobs`` are those of ``folder`` (default, and ``""``: the repository root);
    the whole-commit facts (submodule, .gitmodules, .gitattributes) are of every path."""
    tree = _Tree()
    for record in filter(None, text.split("\0")):
        meta, _, path = record.partition("\t")
        mode, _, rest = meta.partition(" ")
        oid = rest.rpartition(" ")[2]
        tree.submodule = tree.submodule or mode == "160000"
        last = path.rpartition("/")[2]
        tree.gitmodules = tree.gitmodules or _fold(last) == ".gitmodules"
        if last == ".gitattributes" and mode in _REGULAR:
            tree.attributes.append(oid)
        if folder is not None:
            if path == folder or folder.startswith(path + "/"):
                tree.above = mode
            if folder and not path.startswith(folder + "/"):
                continue
            path = path[len(folder) + 1 :] if folder else path
            if mode == "120000":
                tree.links.append(path)
        tree.names.append(path)
        tree.oids[path] = oid
        top, below, _ = path.partition("/")
        tree.root[top] = "040000" if below else mode
        if not below:
            tree.blobs[top] = oid
    return tree


def _changing_attribute(text: str) -> str | None:
    """The first attribute ``check-attr -z`` reports as set (``name`` or ``name=value``)."""
    fields = text.split("\0")
    for index in range(0, len(fields) - 2, 3):
        name, value = fields[index + 1], fields[index + 2]
        if value not in ("unspecified", "unset"):
            return _clean(name if value == "set" else f"{name}={value}", 100)
    return None


def _folder_root(path: Path) -> dict[str, str]:
    """A folder's top-level entries as tree modes; a link is a link, whatever it points to."""
    root: dict[str, str] = {}
    for entry in path.iterdir():
        if entry.is_symlink():
            root[entry.name] = "120000"
        elif entry.is_dir():
            root[entry.name] = "040000"
        else:
            root[entry.name] = "100644" if entry.is_file() else "000000"
    return root


@contextlib.contextmanager
def _clone(
    url: str, commit: str, folder: str | None
) -> Iterator[tuple[str, _Tree, Callable[[str], str]]]:
    """vth's own clone of ``url`` (blobs on demand, nothing checked out): yields the clone's path,
    the commit's tree (with ``folder`` as its root when given) and a reader of one blob. It has
    refused the commit if no branch and no tag of ``url`` holds it, a submodule, a ``.gitmodules``
    (with ``folder``: at any depth) and a ``folder`` that is no folder of the commit. ``""`` is the
    root, under the rules of a folder."""
    source = f"{url} at {commit}"
    with tempfile.TemporaryDirectory(prefix="vth-plugin-look-") as tmp:
        look = str(Path(tmp) / "look")
        clone = ["git", "clone", "--filter=blob:none", "--no-checkout", "--quiet", url, look]
        done = _run(clone, timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)

        def blob(oid: str) -> str:
            done = _run(["git", "-C", look, "cat-file", "blob", oid], timeout=FETCH_TIMEOUT)
            if done.returncode != 0:
                raise _git_failed(url, done)
            return done.stdout or ""

        # a host may serve a commit that is on no branch and no tag (a commit of a fork, one that
        # was pushed over): git fetches it on demand, so the refs are asked too
        exists = ["git", "-C", look, "cat-file", "-e", f"{commit}^{{commit}}"]
        held = ["git", "-C", look, "for-each-ref", "--count=1", "--contains", commit]
        held += ["--format=%(refname)", "refs/remotes", "refs/tags"]
        if _run(exists, timeout=FETCH_TIMEOUT).returncode != 0 or not (
            (found := _run(held, timeout=FETCH_TIMEOUT)).returncode == 0
            and (found.stdout or "").strip()
        ):
            raise DataError(f"{url} has no commit {commit} on a branch or tag")
        listing = ["git", "-C", look, "ls-tree", "-r", "--full-tree", "-z", commit]
        done = _run(listing, timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        tree = _tree(done.stdout or "", folder)
        if tree.submodule or (folder is not None and tree.gitmodules):
            raise _submodules(source)
        if folder is not None and (tree.above is not None or not tree.root):
            raise ConfigError(f"{source} has no folder {folder}")
        from vector_trading.services import plugin_readme_store

        plugin_readme_store.look(look, url, commit, folder, done.stdout or "")
        yield look, tree, blob


def _refuse_lfs(source: str, tree: _Tree, blob: Callable[[str], str]) -> None:
    if any(_LFS_ATTRIBUTE.search(blob(oid)) for oid in tree.attributes):
        raise ConfigError(f"{source} uses Git LFS; vth plugins does not download Git LFS files")


def _inspect(
    spec: PluginSpec,
    *,
    url: str | None,
    commit: str | None,
    path: Path | None,
    folder: str | None = None,
    kind: str | None = None,
) -> Inspected:
    """Read the source before pip runs (step 3); raises the refusals of section 10.

    With ``folder`` (a URL source, CCR-37-3) every read is of ``<folder>/pyproject.toml`` and
    the files under ``<folder>`` (``""``: the root of the repository), the whole-commit checks
    stay, and the ``[tool.vth]`` manifest is read and returned; ``kind`` is the manifest kind a
    catalog row requires. A local folder of a package outside the catalog has that manifest too."""
    if path is not None:
        _check_root(str(path), _folder_root(path))
        text = (path / "pyproject.toml").read_text(encoding="utf-8", errors="replace")
        version = _check_pyproject(spec, str(path), text)
        names = folder_names(path)
        refuse_compiled(str(path), names, text)
        if link := next((name for name in names if (path / name).is_symlink()), None):
            raise ConfigError(f"{path} holds a symbolic link: {_clean(link, 100)}")
        listed = spec in _pm().CATALOG
        return Inspected(None if listed else _manifest(str(path), "", None, text), version)
    if url is None or commit is None:
        raise ConfigError("give exactly one of --url and --path")
    source = f"{url} at {commit}"
    with _clone(url, commit, folder) as (look, tree, blob):
        if tree.links:
            where = f" under {folder}" if folder else ""
            raise ConfigError(
                f"{source} holds a symbolic link{where}: {_clean(tree.links[0], 100)}"
            )
        _check_root(source, tree.root)
        # what git applies to pyproject.toml when pip checks it out (the commit's attributes
        # and the person's): none may change its text, line ends aside
        names = ["check-attr", "-z", "--source", commit, *_CONTENT_ATTRIBUTES]
        target = f"{folder}/pyproject.toml" if folder else "pyproject.toml"
        done = _run(["git", "-C", look, *names, "--", target], timeout=FETCH_TIMEOUT)
        if done.returncode != 0:
            raise _git_failed(url, done)
        changed = _changing_attribute(done.stdout or "")
        if changed is not None:
            raise _refuse_build(source, f"pyproject.toml with the git attribute {changed}")
        text = blob(tree.blobs["pyproject.toml"])
        version = _check_pyproject(spec, source, text)
        refuse_compiled(source, tree.names, text)
        manifest = _manifest(source, folder, kind, text) if folder is not None else None
        _refuse_lfs(source, tree, blob)
        return Inspected(manifest, version)


TRUST = (
    "Install only from a repository you trust: a package is code that runs with your rights, "
    "and its hosts are a declaration to review, not a wall."
)


def _announce(
    spec: PluginSpec,
    url: str | None,
    commit: str | None,
    path: Path | None,
    folder: str | None,
    found: Inspected,
    notice: Callable[[str], None],
) -> None:
    """The notice of step 3, before pip runs: the source, and the manifest when it was read."""
    notice(f"{spec.name}: " + (f"folder {path}" if url is None else f"{url} at {commit}"))
    if found.manifest is None:
        return
    m = found.manifest
    if folder:
        notice(f"folder: {folder}")
    notice(f"kind: {m.kind} (contract revision {m.contract_revision})")
    notice(f"hosts: {', '.join(m.hosts) or 'none'}")
    if m.origins:
        notice(f"sent as the Origin header, never contacted: {', '.join(m.origins)}")
    notice(f"sends: {m.sends}")
    notice(f"credentials: {', '.join(m.credentials) or 'none'}")
    for line in () if m.harness is None else m.harness.sentences():
        notice(line)
    notice(TRUST)


# ---------------------------------------------------------------------- pip

PIP_VERSION_TIMEOUT = 30.0
_LFS = "smudge filter lfs failed"


def _uv_made() -> bool:
    """Whether this environment is a venv uv made (its ``pyvenv.cfg`` has a ``uv`` line)."""
    try:
        text = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return False
    return any(line.partition("=")[0].strip() == "uv" for line in text.splitlines())


def _require_pip() -> None:
    """Refuse an environment without pip: every install runs ``python -m pip``. A venv uv made
    without ``--seed`` has none, and the message says how to add it."""
    done = _run([sys.executable, "-m", "pip", "--version"], timeout=PIP_VERSION_TIMEOUT)
    if done.returncode == 0:
        return
    if _uv_made():
        raise ConfigError(
            f"this Python environment has no pip ({sys.executable}): uv made it without --seed; "
            f"add pip with: uv pip install --python {sys.executable} pip"
        )
    raise ConfigError(f"this Python environment has no pip ({sys.executable}); add pip to it first")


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
    tail = _clean(" | ".join(lines[-5:]), 1000) or f"exit code {done.returncode}"
    raise lost(text, url) or DataError(f"pip failed ({step}): {tail}")
