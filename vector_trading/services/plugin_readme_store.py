"""The README of an installed plugin, kept with it and shown without a request (Spec 41 section
8.2.1).

An install or an update of any kind keeps, from the release it installs, the ``README.md`` of the
plugin, the pictures it names and the manifest (of a profile of either kind none), in
``~/.vector-trading/plugins/readme/<kind>/<owner>/<name>/<version>/`` with a ``kept.json``: the
``commit`` of the release, or for a local folder a ``token`` made of the files. The files come
from the clone the install reads anyway (``look``, called by ``plugin_sources._clone``) or from the
local folder; the limits are those of the reader (``plugin_sources/readme.py``).

``reading`` surrounds a change: only then does a clone also read the README, so a dry run and a
review read none. ``keep`` writes the copy after the change; it never makes the change fail, and a
file that breaks a rule is left out with one notice. ``find``, ``about`` and ``picture`` read the
copies back and check them again: they are files on a disk that anybody may have changed.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import names
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.release import SRC, VERSION
from vector_trading.services.plugin_sources import entry_facts, readme
from vector_trading.services.plugin_sources.base import FileMissing
from vector_trading.services.plugin_sources.raw_http import IMAGE_BYTES, README_BYTES

__all__ = [
    "SOURCE", "Kept", "about", "catalog_kind", "find", "forget", "keep", "keep_change", "look",
    "needs_of_installed", "picture", "reading", "root", "title",
]  # fmt: skip

#: What the asset route calls the copies: no source of a catalog has this id.
SOURCE: Final = "installed"
RECORD: Final = "kept.json"
#: The owner folder of a package whose name says no owner. No owner is called this.
NO_OWNER: Final = "-"
_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,99}")
_HEX = re.compile(r"[0-9a-f]{40}")
_REGULAR = ("100644", "100755")

Notice = Callable[[str], None]
#: Reads one file of a plugin: ``(its path from the plugin's folder, the most bytes)``.
_Read = Callable[[str, int], bytes]


def root() -> Path:
    return Path.home() / ".vector-trading" / "plugins" / "readme"


# ---------------------------------------------------------------------- reading the files


@dataclass(frozen=True)
class _Files:
    """What may be kept of one release: its files, and what was left out and why."""

    files: Mapping[str, bytes] = field(default_factory=dict)
    left_out: tuple[str, ...] = ()


@dataclass
class _Reading:
    """The last clone that was read during a change, and what each clone gave."""

    commit: str | None = None
    files: _Files = field(default_factory=_Files)
    seen: dict[tuple[str, ...], _Files] = field(default_factory=dict)


_READING: ContextVar[_Reading | None] = ContextVar("vth_plugin_readme", default=None)


@contextlib.contextmanager
def reading(change: bool = True) -> Iterator[None]:
    """While a change runs in it, a clone of its source also reads the README of the release; not
    for a dry run (``change`` false)."""
    if not change or _READING.get() is not None:
        yield
        return
    token = _READING.set(_Reading())
    try:
        yield
    finally:
        _READING.reset(token)


def _collect(read: _Read, manifests: Mapping[str, str]) -> _Files:
    """The README, the pictures its body names and those of ``manifests`` (their paths, and the name
    each is kept under) that are there, each within the limits of the reader."""
    try:
        raw = read(readme.README, README_BYTES)
        body = readme.split(raw).body
    except FileMissing:
        return _Files()
    except (ConfigError, DataError, OSError) as exc:
        return _Files(left_out=(str(exc),))
    files = {readme.README: raw}
    left_out = []
    for name in readme.pictures(body):
        try:
            data = read(name, IMAGE_BYTES)
            readme.check_picture(name, data)
        except FileMissing:
            left_out.append(f"{name}: there is no such file")
        except (ConfigError, DataError, OSError) as exc:
            left_out.append(str(exc))
        else:
            files[name] = data
    for path, name in manifests.items():
        try:
            files[name] = read(path, entry_facts.MANIFEST_BYTES)
        except FileMissing:
            continue
        except (ConfigError, DataError, OSError) as exc:
            left_out.append(str(exc))
    return _Files(files, tuple(left_out))


def _entry_folder(folder: str | None) -> str:
    """The folder of a plugin, from the folder of the files to install: without a ``src`` or the
    folder of a version at its end."""
    parts = (folder or "").split("/")
    inner = parts[-1] == SRC or VERSION.fullmatch(parts[-1])
    return "/".join(parts[:-1] if inner else parts)


def look(clone: str, url: str, commit: str, folder: str | None, listing: str) -> None:
    """Called with every clone of a source: during a change (``reading``) read the README of the
    plugin in ``folder``. ``clone`` is the path of the clone and ``listing`` the ``ls-tree -r -z``
    of the whole ``commit``. The manifest beside it is read too. A file is asked for by the object
    the commit names, so no attribute and no setting of git changes its bytes."""
    current = _READING.get()
    if current is None:
        return
    entry = _entry_folder(folder)
    manifests = entry_facts.manifests(folder or "")
    key = (url, commit, entry, *manifests)
    if key not in current.seen:
        read = _from_clone(clone, f"{entry}/" if entry else "", listing)
        current.seen[key] = _collect(read, manifests)
    current.commit, current.files = commit, current.seen[key]


def _from_clone(clone: str, prefix: str, listing: str) -> _Read:
    from vector_trading.services import plugin_sources as rules

    oids = {}
    for record in filter(None, listing.split("\0")):
        meta, _, path = record.partition("\t")
        if path.startswith(prefix) and meta.partition(" ")[0] in _REGULAR:
            oids[path[len(prefix) :]] = meta.rpartition(" ")[2]

    def git(*argv: str) -> str:
        done = rules._run(["git", "-C", clone, *argv], timeout=rules.GIT_TIMEOUT)
        if done.returncode != 0:
            raise DataError("git could not read it")
        return (done.stdout or "").strip()

    def read(name: str, limit: int) -> bytes:
        if name not in oids:
            raise FileMissing(name)
        size = git("cat-file", "-s", oids[name])
        if not size.isdigit() or int(size) > limit:
            raise ConfigError(f"{name} is larger than {limit} bytes")
        written = Path(clone) / Path(git("unpack-file", oids[name])).name
        return written.read_bytes()

    return read


def _from_folder(folder: Path) -> _Read:
    """The files of a local folder; no link is followed, of a file or of ``assets``."""

    def read(name: str, limit: int) -> bytes:
        if "/" in name and (folder / name).parent.is_symlink():
            raise FileMissing(name)
        try:
            fd = os.open(folder / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            raise FileMissing(name) from None
        with os.fdopen(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise FileMissing(name)
            data = file.read(limit + 1)
        if len(data) > limit:
            raise ConfigError(f"{name} is larger than {limit} bytes")
        return data

    return read


# ---------------------------------------------------------------------- writing a copy


def _folder(kind: str, owner: str, name: str) -> Path | None:
    parts = (kind, owner or NO_OWNER, name)
    if not all(part == NO_OWNER or _SEGMENT.fullmatch(part) for part in parts):
        return None
    return root().joinpath(*parts)


def _token(files: Mapping[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return digest.hexdigest()[:40]


def _write(target: Path, files: Mapping[str, bytes], record: dict[str, str]) -> None:
    """Write the copy beside its place and move it there, so a reader never sees half of one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".new-", dir=target.parent))
    try:
        for name, data in {**files, RECORD: json.dumps(record).encode()}.items():
            (scratch / name).parent.mkdir(exist_ok=True)
            (scratch / name).write_bytes(data)
        _drop(target)
        scratch.rename(target)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _drop(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def keep(
    kind: str,
    owner: str,
    name: str,
    version: str,
    *,
    commit: str | None,
    source: Mapping[str, Any] | None,
    only: bool,
    notice: Notice,
) -> None:
    """Keep the README of ``version``, which a change has just installed from ``commit`` or, when
    ``source`` is a local folder, from there. ``only`` says that no other version of it stays
    installed. Nothing is done outside ``reading``; whatever goes wrong is a notice."""
    current = _READING.get()
    base = _folder(kind, owner, name)
    if current is None or base is None or not _SEGMENT.fullmatch(version):
        return
    found, record = _Files(), {"commit": str(commit)}
    if commit is not None and current.commit == commit:
        found = current.files
    elif commit is None and source is not None and source.get("kind") == "folder":
        read = _from_folder(Path(str(source.get("path", ""))))
        found = _collect(read, entry_facts.manifests(""))
        record = {"token": _token(found.files)}
    try:
        for other in base.iterdir() if base.is_dir() else ():
            if other.name == version or only or other.name.startswith("."):
                _drop(other)
        if found.files:
            _write(base / version, found.files, record)
    except OSError as exc:
        notice(f"the README of {name} was not kept: {exc.strerror or type(exc).__name__}")
        return
    if found.left_out:
        what = "without" if found.files else "not kept"
        reasons = "; ".join(text[:120] for text in found.left_out[:3])
        notice(f"the README of {name} is {what}: {reasons}"[:500])


def keep_change(document: dict[str, Any], notice: Notice) -> dict[str, Any]:
    """``keep`` for the ``vt.plugins.change.v1`` document of a package, a profile or a dataset, of
    which one version is installed at a time but of an execution profile. Gives the document
    back."""
    after = document.get("after")
    if document.get("status") != "changed" or not after or _READING.get() is None:
        return document
    try:
        plugin = _installed(str(document["name"]))
        if plugin is not None and plugin.kind != "page":  # a page keeps its own, as it is placed
            keep(
                plugin.kind, plugin.owner, plugin.name, str(after["version"]),
                commit=after["commit"], source=_source(plugin, str(after["version"])),
                only=plugin.kind != "execution-profile", notice=notice,
            )  # fmt: skip
    except (ConfigError, DataError, OSError, ValueError) as exc:
        notice(f"the README of {document['name']} was not kept: {str(exc)[:200]}")
    return document


def forget(kind: str, owner: str, name: str, version: str | None = None) -> None:
    """Drop the copy of a version that was removed, or of the whole plugin."""
    base = _folder(kind, owner, name)
    if base is None or (version is not None and not _SEGMENT.fullmatch(version)):
        return
    with contextlib.suppress(OSError):
        _drop(base if version is None else base / version)
        for folder in (base, base.parent, base.parent.parent):
            folder.rmdir()  # only an empty one


# ---------------------------------------------------------------------- what is installed


def _installed(text: str) -> names.Named | None:
    from vector_trading.services.plugin_sources import lookup

    return names.exact(text, lookup.installed())


def _source(plugin: names.Named, version: str | None = None) -> dict[str, Any] | None:
    """The recorded source of an installed package, profile or dataset; ``version`` says which one
    of an execution profile, else it is the version in use."""
    if plugin.package is not None:
        from vector_trading.services import plugin_manager as pm

        dist = pm._distribution(plugin.package)
        return None if dist is None else pm._source(dist)
    record = _record(plugin, version)
    return None if record is None else record.get("source")


def _record(plugin: names.Named, version: str | None = None) -> dict[str, Any] | None:
    from vector_trading.services import plugin_exec_profiles, plugin_install

    if plugin.kind == "execution-profile" and version is not None:
        return plugin_exec_profiles.record_at(plugin.id, version)
    record: dict[str, Any] | None = plugin_install._copies_of(plugin.kind).record_of(plugin.id)
    return record


def _versions(plugin: names.Named) -> list[str]:
    """The installed versions, first the one that is used, then the newest first."""
    if plugin.package is not None:
        from vector_trading.services import plugin_manager as pm

        dist = pm._distribution(plugin.package)
        return [] if dist is None else [dist.version]
    if plugin.kind == "execution-profile":
        from vector_trading.services import plugin_exec_profiles

        return plugin_exec_profiles.versions_of(plugin.id)
    if plugin.kind != "page":
        record = _record(plugin)
        return [] if record is None else [str(record["version"])]
    from vector_trading.services import js_plugins as host

    found = host.layout(host.plugin_folder(host.plugins_root(), plugin.id))
    others = [str(row["version"]) for row in found.versions if row["version"] != found.current]
    others.sort(key=lambda version: (version_key(version), version), reverse=True)
    return ([str(found.current)] if found.current else []) + others


# ---------------------------------------------------------------------- reading a copy


@dataclass(frozen=True)
class Kept:
    """The copy of one installed version: its files, the ``revision`` of its pictures' addresses,
    the ``commit`` of its release (``None`` for a local folder) and whether it is the version in
    use."""

    plugin: names.Named
    version: str
    folder: Path
    revision: str
    commit: str | None
    current: bool = False


def _kept(plugin: names.Named, version: str) -> Kept | None:
    base = _folder(plugin.kind, plugin.owner, plugin.name)
    if base is None or not _SEGMENT.fullmatch(version):
        return None
    folder = base / version
    try:
        record = json.loads(_from_folder(folder)(RECORD, 1000))
    except (ConfigError, FileMissing, ValueError):
        return None
    if folder.is_symlink() or not isinstance(record, dict):
        return None
    commit, token = record.get("commit"), record.get("token")
    revision = token if commit is None else commit
    if not isinstance(revision, str) or not _HEX.fullmatch(revision):
        return None
    return Kept(plugin, version, folder, revision, commit)


def find(text: str, command: str | None = None) -> tuple[Kept, ...]:
    """The copies of the installed versions of the plugin ``text``, first that of the version in
    use. ``text`` is a full id or an exact package name; with ``command`` it is what a person typed
    on a terminal. Nothing is asked of any host."""
    from vector_trading.services.plugin_sources import lookup

    try:
        plugin = _installed(text)
        if plugin is None and command is not None:
            plugin = lookup.typed(text, command)
    except ConfigError:  # a name that can mean two: the look in the catalog says so
        return ()
    if plugin is None:
        return ()
    found = []
    for index, version in enumerate(_versions(plugin)):
        if (kept := _kept(plugin, version)) is not None:
            found.append(replace(kept, current=index == 0))
    return tuple(found)


def needs_of_installed(plugin_id: str, state: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """What the installed package or dataset recipe ``plugin_id`` needs (``entry_facts.facts_of``),
    and of a chat harness its table ``harness``, from the manifest that was kept with it: nothing
    of it is imported or asked for. ``state`` is its ``{version, commit}``. ``None`` when none is
    kept, or it is that of another version or commit, as after a change past vth."""
    if not state or not state.get("version"):
        return None
    kept = next((one for one in find(plugin_id) if one.current), None)
    if kept is None or (kept.version, kept.commit) != (state["version"], state.get("commit")):
        return None
    if kept.commit is None and (_source(kept.plugin) or {}).get("kind") != "folder":
        return None
    read, kind = _from_folder(kept.folder), catalog_kind(kept.plugin)
    needs: dict[str, Any] | None = entry_facts.kept_facts(kind, read)["needs"]
    if needs is None or kind != "harness":
        return needs
    table = entry_facts.kept_harness(read)
    return None if table is None else {**needs, "harness": table}


def catalog_kind(plugin: names.Named) -> str:
    """The kind of an installed plugin in the words of the catalog (``CatalogEntry.kind``)."""
    kind = {"page": "js", "dataset": "source" if plugin.package else "dataset"}
    return kind.get(plugin.kind, plugin.kind)


def title(kept: Kept) -> str:
    """The title of an installed plugin: that of the manifest of a page, else its name."""
    if kept.plugin.kind == "page":
        from vector_trading.services.plugin_js_store import _manifest_of

        manifest = _manifest_of(kept.plugin.id)
        if manifest is not None:
            return str(manifest["title"])
    return kept.plugin.display_name


def about(kept: Kept) -> dict[str, Any] | None:
    """``description``, ``changelog``, ``changes``, ``readme``, ``needs``, ``recipe`` and
    ``execution_profile`` of ``vt.plugins.entry.v1`` from a copy; ``None`` when the copy cannot be
    read any more. A copy that was kept without the manifest knows neither ``needs`` nor ``recipe``.
    """
    read = _from_folder(kept.folder)
    try:
        text = readme.split(read(readme.README, README_BYTES))
    except (ConfigError, FileMissing, OSError):
        return None
    plugin = kept.plugin
    base = f"{plugin.kind}/{plugin.owner or NO_OWNER}/{plugin.name}"
    return {
        "description": text.body,
        "changelog": readme.changelog(text.front),
        "changes": readme.changes(text.front),
        "readme": {
            "state": "ready", "from": SOURCE, "version": kept.version, "commit": kept.commit,
            "cut": text.cut,
            "pictures": [
                {"file": file, "url": readme.asset_url(SOURCE, kept.revision, f"{base}/{file}")}
                for file in readme.pictures(text.body)
                if (kept.folder / file).is_file()
            ],
        },
        **entry_facts.kept_facts(catalog_kind(plugin), read),
        "execution_profile": entry_facts.stored_facts(
            catalog_kind(plugin), plugin.id, kept.version
        ),
    }  # fmt: skip


def picture(revision: str, path: str) -> bytes | None:
    """The bytes of the picture ``path`` (``<kind>/<owner>/<name>/assets/<file>``) of the copy that
    ``revision`` names, when the README of that copy names it; ``None`` when there is none."""
    match = readme.PICTURE_PATH.fullmatch(path)
    if match is None or not _HEX.fullmatch(revision):
        return None
    kind, owner, name = match["entry"].split("/")
    base = _folder(kind, owner, name)
    for folder in sorted(base.iterdir()) if base is not None and base.is_dir() else ():
        plugin = names.Named(f"{owner}/{name}", owner, name, kind, False)
        kept = _kept(plugin, folder.name)
        if kept is None or kept.revision != revision:
            continue
        read = _from_folder(folder)
        with contextlib.suppress(ConfigError, FileMissing, OSError):
            if match["file"] in readme.pictures(
                readme.split(read(readme.README, README_BYTES)).body
            ):
                return read(match["file"], IMAGE_BYTES)
    return None
