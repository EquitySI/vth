"""The release rules of the community checker (``check.py``, step 1, Spec 41 section 17.8).

A version is a release, a commit of the repository, and no folder: ``ENT-VERSION-FOLDER`` refuses a
folder named like a version. A released version never changes: ``ENT-RELEASED`` refuses an entry
that states a released version and whose payload (``release.payload``: what an install writes)
differs from the payload of that release. The files of the release are read from the git clone that
holds the entry (or the one the caller names) at the commit the catalog lists, else at the release
tag, in ``src/`` or in the version folder of an older release. A version that is not released has
nothing to compare with, and the report says so. A commit or a tag that a shallow clone may have cut
off is an error, never a pass. Nothing here opens a network connection: git runs without any
transport.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.check_repo import git, git_bytes
from vector_trading.extensions.contracts import FILE_MAX_BYTES, no_duplicate_keys, plugin_kind
from vector_trading.extensions.release import (
    MANIFEST_OF,
    SRC,
    VERSION,
    Shape,
    payload,
    payload_digest,
    release_tag,
    shape_of,
)
from vector_trading.extensions.rules import (
    CATALOG_KIND_OF,
    KIND_OF_FORM,
    PACKAGE_FORMS,
    Finding,
    Form,
)

__all__ = [
    "Clone",
    "clone_of",
    "identity",
    "listed_version",
    "released_findings",
    "shape_of_form",
    "version_folder_findings",
]

_VERSION_FOLDER = re.compile(r"v?\d+\.\d+\.\d+(?:[-+].*)?", re.ASCII | re.DOTALL)
_COMMIT = re.compile(r"[0-9a-f]{40}")
_CATALOG_MAX_BYTES: Final = 1_000_000
_FULL_HISTORY: Final = "fetch the full history and the tags"
#: The most changed files a finding names.
_NAMED_MAX: Final = 5
#: The version 1 folder of each package form that had one, whose entries are ``<owner>.<name>``.
_TOP_FOLDER: Final = {"execution": "execution", "data": "data", "broker": "broker"}


def shape_of_form(form: Form) -> Shape:
    """How the files of an entry of ``form`` are laid out (``release.Shape``)."""
    return shape_of(CATALOG_KIND_OF[form])


# ---------------------------------------------------------------------------- the entry's names


def identity(form: Form, entry: Path) -> tuple[str, str]:
    """``(owner, name)`` as the folder of the entry says them: ``<kind>/<owner>/<name>``, and for a
    package also the version 1 folders ``<owner>.<name>`` and ``<kind>/<slug>`` of the packages that
    predate the owners. Neither is checked here. ``ConfigError`` for a version 1 folder of a package
    that is none of those."""
    parent, name = entry.parent.name, entry.name
    if form not in PACKAGE_FORMS:
        return parent, name
    owner, dot, slug = name.partition(".")
    if dot:
        return owner, slug
    if parent == _TOP_FOLDER.get(form):
        if not any(package.folder == f"{parent}/{name}" for package in ids.LEGACY.values()):
            raise ConfigError(
                f"the folder must be <kind>/<owner>/<name>; found {parent}/{name}, which names no "
                "owner."
            )
        return ids.MAINTAINER_OWNER, name
    return parent, name


# ------------------------------------------------------------------------------- the catalog


def listed_version(
    catalog: Path, form: Form, entry: Path, version: str
) -> tuple[Mapping[str, Any], str | None] | None:
    """The object of ``version`` on the entry's line of the catalog ``catalog`` (``index.json``,
    version 1 to 4) and the folder the line itself names (a version 1 package); ``None`` when no
    line lists it. ``ConfigError`` when the file is no catalog."""
    try:
        with catalog.open("rb") as handle:
            raw = handle.read(_CATALOG_MAX_BYTES + 1)
        if len(raw) > _CATALOG_MAX_BYTES:
            raise ValueError(f"over {_CATALOG_MAX_BYTES} bytes")
        document = json.loads(raw, object_pairs_hook=no_duplicate_keys)
    except (OSError, ValueError, RecursionError) as exc:
        raise ConfigError(f"--catalog {catalog} is not a readable catalog ({exc}).") from exc
    lines = None
    if isinstance(document, dict):
        lines = document.get("entries", document.get("plugins"))
    if not isinstance(lines, list):
        raise ConfigError(f"--catalog {catalog} has no list of entries.")
    try:
        wanted = identity(form, entry)
    except ConfigError:
        return None
    for line in lines:
        if not isinstance(line, dict) or not _same_entry(line, form, wanted):
            continue
        versions = line.get("versions")
        for item in versions if isinstance(versions, list) else []:
            if isinstance(item, dict) and item.get("version") == version:
                folder = line.get("folder")
                return item, folder if isinstance(folder, str) else None
    return None


def _same_entry(line: Mapping[str, Any], form: Form, wanted: tuple[str, str]) -> bool:
    """Whether a catalog line is the one of the entry ``(owner, name)`` of ``form``. A version 1
    line names a package by its distribution name and has no ``package``."""
    try:
        said = str(line.get("kind", "js"))  # absent: a version 1 page
        kind = plugin_kind(said)
    except ConfigError:
        return False
    package = "package" in line or said in ("source", "connector", "execution")
    if kind != KIND_OF_FORM[form] or package != (form in PACKAGE_FORMS):
        return False
    owner, name = line.get("owner", ids.MAINTAINER_OWNER), line.get("name")
    if package and isinstance(name, str):
        legacy = ids.legacy_package(name)
        name = legacy.slug if legacy is not None else name.rpartition(".")[2]
    return (owner, name) == wanted


# --------------------------------------------------------------------------------- the clone


@dataclass(frozen=True)
class Clone:
    """A git clone and the folder of the entry in it (``place``, empty for its root)."""

    root: Path
    place: str

    def _shallow(self) -> bool:
        return git(self.root, "rev-parse", "--is-shallow-repository").stdout.strip() != "false"

    def commit(self, name: str) -> str | None:
        """The commit of ``name`` (a commit id, or a tag of either kind), or ``None``."""
        done = git(self.root, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        found = done.stdout.strip()
        return found if done.returncode == 0 and _COMMIT.fullmatch(found) else None

    def released(self, commit: str | None, tag: str) -> str | None:
        """The commit of a release: ``commit`` when the catalog names one, else that of ``tag``;
        ``None`` when the version has no tag. ``ConfigError`` when it is missing and the clone may
        have cut it off."""
        if commit is not None:
            if self.commit(commit) is None:
                raise ConfigError(
                    f"the release commit {commit[:12]} is not in {self.root.name}: {_FULL_HISTORY}."
                )
            return commit
        found = self.commit(f"refs/tags/{tag}")
        if found is None and self._shallow():
            raise ConfigError(
                f"this shallow clone has no tag {tag}, so whether the version is released is not "
                f"known: {_FULL_HISTORY}."
            )
        return found

    def files(self, commit: str, folder: str, only: tuple[str, ...] = ()) -> dict[str, bytes]:
        """The plain files at ``commit`` under ``folder`` (or its paths ``only``), relative to it,
        each read to ``FILE_MAX_BYTES + 1`` bytes like the files of the entry."""
        prefix = f"{folder}/" if folder else ""
        paths = [f"{prefix}{name}" for name in only] or ([folder] if folder else [])
        done = git_bytes(self.root, "ls-tree", "-r", "-z", "--full-tree", commit, "--", *paths)
        if done.returncode != 0:
            raise ConfigError(f"git cannot list {folder or '.'} at {commit[:12]}: {_said(done)}")
        found: list[tuple[str, bytes]] = []
        for item in done.stdout.split(b"\0"):
            head, _, raw = item.partition(b"\t")
            mode, _, rest = head.partition(b" ")
            if mode in (b"100644", b"100755"):
                path = raw.decode("utf-8", "surrogateescape")
                found.append((path.removeprefix(prefix), rest.rpartition(b" ")[2]))
        contents = self._blobs([oid for _, oid in found])
        return {name: contents[oid] for name, oid in found}

    def _blobs(self, oids: list[bytes]) -> dict[bytes, bytes]:
        asked = sorted(set(oids))
        done = git_bytes(
            self.root, "cat-file", "--batch", stdin=b"".join(oid + b"\n" for oid in asked)
        )
        out: dict[bytes, bytes] = {}
        at = 0
        for oid in asked:
            end = done.stdout.find(b"\n", at)
            head = done.stdout[at:end].split(b" ") if end >= 0 else []
            if len(head) != 3 or head[:2] != [oid, b"blob"]:
                raise ConfigError(f"git cannot read a file of the release: {_FULL_HISTORY}.")
            size = int(head[2])
            out[oid] = done.stdout[end + 1 : end + 1 + min(size, FILE_MAX_BYTES + 1)]
            at = end + 1 + size + 1
        return out


def _said(done: Any) -> str:
    text = done.stderr if isinstance(done.stderr, str) else done.stderr.decode("utf-8", "replace")
    return " ".join(text.split())[:300]


def _place(text: str) -> str:
    """``--place`` as a folder inside the clone: ``""`` or ``a/b/c``."""
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts or "\\" in text or "\0" in text:
        raise ConfigError(f"--place {text!r} is not a folder inside the repository.")
    return "" if str(path) == "." else str(path)


def clone_of(entry: Path, repository: Path | None, place: str | None) -> Clone | str:
    """The clone to compare ``entry`` with: ``repository`` (its root) and ``place``, the entry's
    folder in it; by default the clone that holds the entry and the folder it is there. Without any,
    the reason as a text. ``ConfigError`` for a ``repository`` that is no clone, a ``place`` outside
    it, or one that is needed and not given."""
    wanted = None if place is None else _place(place)
    if shutil.which("git") is None and repository is None:
        return "git is not installed"
    if repository is not None:
        if not repository.is_dir():
            raise ConfigError(f"--repository {repository} is not a folder.")
        root = _top(repository)
        if root is None or root.resolve() != repository.resolve():
            raise ConfigError(f"--repository {repository} is not the root of a git clone.")
        if wanted is None:
            here = entry.resolve()
            if not here.is_relative_to(root.resolve()):
                raise ConfigError("--repository needs --place, the folder of the entry in it.")
            wanted = _place(here.relative_to(root.resolve()).as_posix())
        return Clone(root, wanted)
    root = _top(entry)
    if root is None:
        return "the entry is in no git clone"
    if wanted is None:
        wanted = _place(entry.resolve().relative_to(root.resolve()).as_posix())
    return Clone(root, wanted)


def _top(folder: Path) -> Path | None:
    """The root of the clone that holds ``folder``; ``None`` when there is none. A clone git
    refuses to read (another user's, a damaged one) is an error, not "no clone"."""
    done = git(folder, "rev-parse", "--show-toplevel")
    if done.returncode == 0 and done.stdout.strip():
        return Path(done.stdout.removesuffix("\n"))
    if "not a git repository" in done.stderr:
        return None
    raise ConfigError(f"git cannot read the clone of {folder.name}: {_said(done)}")


# --------------------------------------------------------------------------------- the rules


def version_folder_findings(shape: Shape, paths: list[str]) -> list[Finding]:
    """``ENT-VERSION-FOLDER``: each topmost folder of ``paths``, at any depth, named like a
    version."""
    found: set[str] = set()
    for path in paths:
        parts = path.split("/")[:-1]
        for n, part in enumerate(parts, 1):
            if _VERSION_FOLDER.fullmatch(part):
                found.add("/".join(parts[:n]))
                break
    return [
        Finding(folder, 0, "ENT-VERSION-FOLDER",
                f"{folder}/ is named like a version. A version is a release, not a folder: put the "
                f"code in {SRC}/ and write the version in {MANIFEST_OF[shape]}.")
        for folder in sorted(found)
    ]  # fmt: skip


def _release_files(
    shape: Shape, clone: Clone, commit: str, folders: tuple[tuple[str, bool], ...]
) -> dict[str, bytes]:
    """The payload of the release at ``commit``, from the first of ``folders`` (and whether it is a
    version folder) that holds the manifest."""
    manifest = MANIFEST_OF[shape]
    for folder, version_folder in folders:
        name = manifest.rpartition("/")[2] if version_folder else manifest
        files = clone.files(commit, folder, () if version_folder else (SRC, "pyproject.toml"))
        if name not in files:
            continue
        try:
            return payload(shape, files)
        except ConfigError as exc:
            raise ConfigError(f"the release at {commit[:12]} cannot be read: {exc}") from exc
    where = " or ".join(folder or "the root" for folder, _ in folders)
    raise ConfigError(f"the release at {commit[:12]} has no {manifest} in {where}.")


def released_findings(
    form: Form,
    files: Mapping[str, bytes],
    version: str | None,
    clone: Clone | str,
    listed: tuple[Mapping[str, Any], str | None] | None,
) -> tuple[list[Finding], str | None]:
    """``ENT-RELEASED``: the entry ``files`` states ``version``; its payload must be that of the
    release, when it is released. ``listed`` is the catalog's object of the version
    (``listed_version``). Returns the finding, or why there was nothing to compare with."""
    if version is None or not VERSION.fullmatch(version):
        return [], "the manifest states no version"
    if isinstance(clone, str):
        return [], clone
    shape = shape_of_form(form)
    line, line_folder = listed or ({}, None)
    named = line.get("commit")
    if named is not None and (not isinstance(named, str) or not _COMMIT.fullmatch(named)):
        raise ConfigError(f"the catalog names no full commit for {version}.")
    tag = release_tag(version, clone.place)
    commit = clone.released(named, tag)
    if commit is None:
        return [], f"{version} is not released, there is no tag {tag}"
    old = f"{clone.place}/{version}" if clone.place else version
    folder = line.get("folder", line_folder) if named is not None else None
    folders: tuple[tuple[str, bool], ...]
    if isinstance(folder, str):
        folders = ((folder, shape != "package"),)
    else:
        folders = ((clone.place, False), *(((old, True),) if named is None else ()))
    released = _release_files(shape, clone, commit, folders)
    try:
        current = payload(shape, files)
    except ConfigError as exc:
        return [
            Finding(MANIFEST_OF[shape], 0, "ENT-RELEASED",
                    f"{version} is released at {commit[:12]} and the entry cannot be compared with "
                    f"it: {exc}")
        ], None  # fmt: skip
    if payload_digest(current) == payload_digest(released):
        return [], None
    changed = sorted(
        name for name in {*current, *released} if current.get(name) != released.get(name)
    )
    shown = ", ".join(changed[:_NAMED_MAX])
    verb = "differs" if len(changed) == 1 else "differ"
    manifest = MANIFEST_OF[shape]
    return [
        Finding(manifest, 0, "ENT-RELEASED",
                f"{version} is released at {commit[:12]} and {shown} {verb} from it. A released "
                f"version never changes: give the next version in {manifest}.")
    ], None  # fmt: skip
