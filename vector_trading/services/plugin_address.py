"""Install and update a plugin of any kind from an address or a local folder (Spec 37 section 4.1).

``install`` finds the one plugin at a git address or in a folder, says whose it is and which
version, and hands it to the installer of its kind: the staged pip install of ``plugin_manager`` for
a package, the store of ``plugin_js_versions`` for a page, ``plugin_profiles``, ``plugin_datasets``
and ``plugin_exec_profiles`` for a file. Which commit is taken, where the plugin is in it and what
it is called are the pure rules of ``plugin_sources.releases``. The record of what is installed
names the address and the plugin's folder in it, or the local folder; ``follow`` reads it again.

Everything here runs under the plugin lock, for a person at a terminal only. git reads the names of
the release tags and the files of the plugin from the typed address and from no other host; nothing
about this machine is sent. Whatever is refused is refused before anything is written.
"""

from __future__ import annotations

import contextlib
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids, names
from vector_trading.extensions.release import (
    SRC,
    VERSION,
    Shape,
    manifest_path,
    other_version,
    release_tag,
    stated_version,
)
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources import lookup, releases
from vector_trading.services.plugin_sources.compiled import folder_names
from vector_trading.services.settings import Settings, load_settings

__all__ = [
    "Found",
    "announce",
    "follow",
    "install",
    "js_install",
    "place",
    "source_of",
]

Notice = Callable[[str], None]
Progress = Callable[..., None]

#: The largest manifest that is read to find a plugin; the installer of its kind has its own limit.
MANIFEST_BYTES: Final = 1_000_000
#: What a person calls each shape, and the top folder it may have in a repository of many owners.
KINDS: Final = {s: s for s in ("page", "profile", "execution-profile")} | {"recipe": "dataset"}
_TOPS: Final[dict[Shape, frozenset[str]]] = {
    "page": frozenset({"page", "plugins"}),
    "profile": frozenset({"profile"}),
    "recipe": frozenset({"dataset"}),
    "execution-profile": frozenset({"execution-profile"}),
    "package": frozenset({"connector", "dataset", "execution", "harness", "data", "broker"}),
}


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


@dataclass(frozen=True)
class Found:
    """One plugin at an address (``url`` and ``commit``) or in a local folder (``path``).

    ``name`` is what its manifest calls it (``None`` for a profile or a recipe, whose manifest has
    no name) and ``version`` the version it is; ``payload`` is the folder of the files to install,
    from the root of the repository, or relative to ``path``. ``source`` is what the record says of
    where it came from; ``chosen`` the release, commit or head that was read."""

    shape: Shape
    name: str | None
    version: str | None
    payload: str
    source: dict[str, Any]
    url: str | None = None
    commit: str | None = None
    path: Path | None = None
    chosen: releases.Chosen | None = None

    @property
    def where(self) -> str:
        return str(self.path) if self.url is None else f"{self.url} at {self.commit}"

    @property
    def folder(self) -> Path:
        """The local folder of the files to install."""
        return Path(self.path or "") / self.payload


# ---------------------------------------------------------------------- finding the plugin


def _stated(shape: Shape, where: str, text: str) -> tuple[str | None, str | None]:
    """``(name, version)`` as the manifest ``text`` states them."""
    if shape == "page":
        from vector_trading.services.plugin_js import read_manifest

        manifest = read_manifest(where, text)
        return manifest.name, manifest.version
    if shape == "package":
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            data = {}
        project = data.get("project")
        name = project.get("name") if isinstance(project, dict) else None
        if not isinstance(name, str) or not name:
            rules._build_rule(where, data)
            raise ConfigError(f"{where}: pyproject.toml states no [project].name")
        return rules._clean(name, 100), stated_version(shape, text)
    return None, stated_version(shape, text)


def _look(url: str, folder: str, chosen: releases.Chosen) -> Found:
    """The plugin in ``folder`` (``""``: the root) of ``url`` at the chosen commit."""
    commit = chosen.commit
    at = f"{url} at {commit}"
    where = f"{folder or 'the root'} of {at}"
    with rules._clone(url, commit, folder) as (look, tree, blob):
        shape, inner = releases.locate(
            tree.oids, where=where, version=chosen.version, own_folder=bool(folder),
            hint="" if folder else "; name its folder with --folder",
        )  # fmt: skip
        if shape == "package" and not inner:
            rules._check_root(at, tree.root)
        manifest = manifest_path(shape, inner)
        if manifest in tree.links:
            raise ConfigError(f"{where} holds a symbolic link: {manifest}")
        oid = tree.oids[manifest]
        size = rules._run(["git", "-C", look, "cat-file", "-s", oid], timeout=rules.GIT_TIMEOUT)
        if size.returncode != 0:
            raise rules._git_failed(url, size)
        if int((size.stdout or "0").strip() or 0) > MANIFEST_BYTES:
            raise ConfigError(f"{manifest} of {at} is larger than {MANIFEST_BYTES} bytes")
        name, version = _stated(shape, at, blob(oid))
    if version is None and shape in ("profile", "recipe") and inner == chosen.version:
        version = inner  # a version folder: its manifest states none
    if chosen.by == "release" and version != chosen.version:
        raise other_version(url, str(chosen.version), commit, version)
    payload = "/".join(part for part in (folder, inner) if part)
    source = {"kind": "git", "url": url, "folder": folder}
    return Found(shape, name, version, payload, source, url, commit, chosen=chosen)


def _look_local(path: Path) -> Found:
    """The plugin in the local folder ``path``: one with ``src/``, the folder of an old version, or
    a page itself."""
    shape, inner = releases.locate(
        folder_names(path), where=str(path), version=None, own_folder=True, any_kind=True
    )
    if shape == "package":
        rules._check_root(str(path), rules._folder_root(path))
    manifest = path / manifest_path(shape, inner)
    if manifest.is_symlink() or not manifest.is_file():
        raise ConfigError(f"{path} holds a symbolic link: {manifest_path(shape, inner)}")
    if manifest.stat().st_size > MANIFEST_BYTES:
        raise ConfigError(f"{manifest} is larger than {MANIFEST_BYTES} bytes")
    text = manifest.read_text(encoding="utf-8", errors="replace")
    name, version = _stated(shape, str(path), text)
    if version is None and shape in ("profile", "recipe") and not inner:
        if not VERSION.fullmatch(path.name):
            raise ConfigError(
                f"{path} holds {manifest.name} outside {SRC}/, as the folder of one version does: "
                "such a folder is named after its version, such as 1.0.0"
            )
        version = path.name
    return Found(shape, name, version, inner, {"kind": "folder", "path": str(path)}, path=path)


def _named(found: Found, folder: str, typed: str | None, notice: Notice) -> str:
    """The id of ``found``, which a person called ``typed`` or did not name."""
    package = found.shape == "package"
    if found.url is not None:
        top = folder.partition("/")[0]
        shared = folder.count("/") >= 2 and any(top in tops for tops in _TOPS.values())
        if shared and top not in _TOPS[found.shape]:
            raise ConfigError(f"{folder} of {found.where} holds a {found.shape}, not a {top}")
        plugin_id, said = releases.identify(found.url, folder, typed, found.name, package=package)
        if said is not None:
            notice(said)
        return plugin_id
    if package:
        name = str(found.name)
        given = None if typed is None else names.split(typed)
        who = ids.legacy_package(name)
        held = (who.owner, who.slug) if who is not None else rules.namespaced_id(name)
        same = typed is None or ids.pip_key(typed) == ids.pip_key(name)
        if not same and (given is None or given != held):
            raise ConfigError(f"{found.path} holds the package {name}, not {typed}")
        return name
    given = None if typed is None else names.split(typed)
    if given is None:
        raise ConfigError(
            f"a folder does not say whose {KINDS[found.shape]} it holds: give the full id "
            "<owner>/<name>"
        )
    if found.name not in (None, given[1]):
        raise ConfigError(f"{found.path} holds the page {found.name}, not {typed}")
    return ids.js_id(*given, maintainer=True)


# ---------------------------------------------------------------------- what is installed


def source_of(record: dict[str, Any] | None) -> dict[str, Any]:
    """The source of a profile or a dataset record. One of the catalog has no ``kind``."""
    source = (record or {}).get("source")
    if isinstance(source, dict) and source.get("kind") in ("git", "folder"):
        return source
    known = source if isinstance(source, dict) else {}
    return {"kind": "catalog", "id": known.get("id"), "url": known.get("url")}


def _record_of(shape: Shape, plugin_id: str, version: str) -> tuple[dict[str, Any], str | None]:
    """``(source, commit)`` that ``plugin_id`` is installed from at ``version``; ``{}`` when that
    version is not installed."""
    record: dict[str, Any] | None
    if shape == "package":
        pm = _pm()
        dist = pm._distribution(pm._package_spec(plugin_id).name)
        source = pm._source(dist) if dist is not None and dist.version == version else None
        return source or {}, (source or {}).get("commit")
    if shape == "page":
        from vector_trading.services.plugin_js_store import _host
        from vector_trading.services.plugin_js_versions import _folder_of

        folder = _folder_of(plugin_id, must_exist=False) / version
        record = _host().read_record(folder) if folder.is_dir() else None
        return (record or {}).get("source") or {}, (record or {}).get("commit")
    from vector_trading.services import plugin_datasets, plugin_exec_profiles, plugin_profiles

    module: Any = plugin_profiles if shape == "profile" else plugin_datasets
    record = module.record_of(plugin_id)
    if shape == "execution-profile":  # its versions stand side by side
        record = plugin_exec_profiles.record_at(plugin_id, version)
    if record is None or record.get("version") != version:
        return {}, None
    return source_of(record), record.get("commit")


def _entry_folder(folder: str | None, version: str) -> str:
    """The folder of the plugin that a record names: without a version folder at its end."""
    parts = (folder or "").split("/")
    return "/".join(parts[:-1] if parts[-1] == version else parts)


def _refuse_moved(found: Found, plugin_id: str) -> None:
    """A release that is installed from the same address never becomes another commit."""
    if found.chosen is None or found.chosen.by != "release" or found.version is None:
        return
    source, commit = _record_of(found.shape, plugin_id, found.version)
    if (
        source.get("kind") == "git"
        and (source.get("url"), _entry_folder(source.get("folder"), found.version))
        == (found.url, found.source["folder"])
        and commit != found.commit
    ):
        raise releases.moved(str(found.url), found.version)


# ---------------------------------------------------------------------- install


def announce(found: Found, plugin_id: str, notice: Notice) -> None:
    if found.shape != "package":  # the kind of a package is in the manifest its installer shows
        notice(f"kind: {KINDS[found.shape]}")
    notice(f"id: {plugin_id}")
    notice(f"version: {found.version or 'what the build says'}")
    if found.commit is not None:
        notice(f"commit: {found.commit}")
    if found.shape in ("profile", "execution-profile"):
        notice("hosts: none")
        notice("sends: nothing")
    if found.shape != "package":
        notice("credentials: none")


def _no_release(url: str, folder: str, found: releases.Releases) -> str:
    has = "only releases that are yanked or a prerelease" if found.tags else "no release"
    return (
        f"{url} has {has} (a tag such as {release_tag('1.0.0', folder)}): the newest commit is "
        "installed and cannot be rolled back by version"
    )


def place(
    action: str,
    found: Found,
    plugin_id: str,
    *,
    settings: Settings | None,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """Hand ``found`` to the installer of its kind; the caller holds the lock."""
    if found.shape == "package":
        from vector_trading.services import plugin_packages

        return plugin_packages.place_package(
            action, found, plugin_id, dry_run=dry_run, notice=notice, progress=progress
        )
    if found.shape == "page":
        return _place_page(found, plugin_id, dry_run=dry_run, notice=notice, progress=progress)
    settings = settings or load_settings()
    if found.shape == "execution-profile":
        from vector_trading.services import plugin_exec_profiles

        return plugin_exec_profiles.place_found(
            action, found, plugin_id, settings=settings, dry_run=dry_run, notice=notice
        )
    from vector_trading.services import plugin_datasets, plugin_install, plugin_profiles

    profile = found.shape == "profile"
    filename = "profile.yaml" if profile else "dataset.json"
    limit = plugin_profiles.PROFILE_BYTES if profile else plugin_datasets.RECIPE_BYTES
    src = found.payload.rpartition("/")[2] == SRC
    beside = frozenset({"assets"}) if profile and not src else frozenset()
    if found.url is not None:
        text = plugin_install.read_file(
            found.url, str(found.commit), found.payload, filename, limit, beside=beside
        )
    else:
        text = plugin_install.read_local(found.folder, filename, limit, beside=beside)
    if profile:
        return plugin_profiles.place_profile(
            plugin_id, str(found.version), found.commit, text, src=src, source=found.source,
            settings=settings, dry_run=dry_run, notice=notice, action=action,
        )  # fmt: skip
    return plugin_datasets.place_dataset(
        plugin_id, str(found.version), found.commit, text, src=src, source=found.source,
        settings=settings, dry_run=dry_run, notice=notice, progress=progress, action=action,
    )  # fmt: skip


def _place_page(
    found: Found, plugin_id: str, *, dry_run: bool, notice: Notice, progress: Progress
) -> dict[str, Any]:
    from vector_trading.services import plugin_js_versions as versions
    from vector_trading.services.plugin_js import _announce
    from vector_trading.services.plugin_js_store import _drop_review, _names_of, _state

    at = stage_args(found)
    shown = _names_of(plugin_id, found.source)[0]
    progress("inspect", 20.0, "reading the source")
    if dry_run:
        return versions._dry_run(plugin_id, shown, found.source, _state(plugin_id), at, notice)
    with versions.stage(plugin_id, **at, source=found.source) as staged:
        _announce(
            shown, at["url"], at["commit"], at["path"], at["folder"], staged.manifest,
            staged.checks, notice,
        )  # fmt: skip
        progress("install", 60.0, "copying")
        done = versions.place(staged, action="js-install", notice=notice)
    _drop_review(plugin_id)
    return done


def stage_args(found: Found) -> dict[str, Any]:
    """What ``plugin_js_versions.stage`` needs to read the page ``found``: its ``url``, ``commit``,
    ``path`` and ``folder``."""
    if found.url is None:
        return {"url": None, "commit": None, "path": found.folder, "folder": None}
    return {"url": found.url, "commit": found.commit, "path": None, "folder": found.payload}


def _install(
    typed: str | None,
    *,
    url: str | None,
    path: str | None,
    version: str | None,
    commit: str | None,
    folder: str | None,
    allow_yanked: bool,
    dry_run: bool,
    settings: Settings | None,
    notice: Notice,
    progress: Progress,
    check_url: Callable[[str], str] | None = None,
    only: Shape | None = None,
) -> tuple[Found, dict[str, Any]]:
    """``(what was found, the change document of its installer)``; with ``only`` a plugin of any
    other shape is refused."""
    pm = _pm()
    if (url is None) == (path is None):
        raise ConfigError("give exactly one of --url and --path")
    if url is None and (commit is not None or folder is not None):
        raise ConfigError("--folder and --commit work only with a git URL")
    if url is None and (version is not None or allow_yanked):
        raise ConfigError(
            "--version and --allow-yanked work with --url or with an install from the catalog; a "
            "folder holds one version"
        )
    if version is not None and commit is not None:
        raise ConfigError("give --version or --commit, not both")
    checked_folder = releases.check_folder(folder) if folder is not None else ""
    checked_commit = rules._check_commit(commit) if commit is not None else None
    if typed is not None and names.split(typed) is None:
        if not pm._NAME.fullmatch(rules._normalize(typed)[:120]) or len(typed) > 100:
            raise ConfigError(
                f"'{rules._clean(typed, 100)}' is no plugin name: give the full id <owner>/<name>, "
                "or the exact name of a package"
            )
        pm._refuse_frozen()  # the name of a package
    if url is not None:
        url = (check_url or pm._check_url)(lookup.address(url, notice))
    local = rules._check_folder(path) if path is not None else None
    with contextlib.nullcontext() if dry_run else pm._locked():
        progress("resolve", 2.0, "reading the source")
        if url is not None:
            rules._require_git(url)
            held = releases.read(url, checked_folder)
            chosen = releases.choose(
                held, url, version=version, commit=checked_commit, allow_yanked=allow_yanked
            )
            if chosen.by == "head":
                notice(_no_release(url, checked_folder, held))
            if chosen.by == "release" and chosen.version in held.yanked:
                notice(f"{chosen.version} of {url} is yanked: you named it, so it installs")
            found = _look(url, checked_folder, chosen)
        else:
            found = _look_local(Path(str(local)))
        if only not in (None, found.shape):
            raise ConfigError(
                f"{found.where} holds a {found.shape}, not a {only}: use vth plugins install"
            )
        plugin_id = _named(found, checked_folder, typed, notice)
        _refuse_moved(found, plugin_id)
        announce(found, plugin_id, notice)
        doc = place(
            "install", found, plugin_id, settings=settings, dry_run=dry_run, notice=notice,
            progress=progress,
        )  # fmt: skip
    return found, doc


def install(
    typed: str | None,
    *,
    url: str | None,
    path: str | None,
    version: str | None = None,
    commit: str | None = None,
    folder: str | None = None,
    allow_yanked: bool = False,
    dry_run: bool = False,
    settings: Settings,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """``vth plugins install [NAME] --url URL`` or ``--path DIR``: the plugin there, of any kind;
    ``vt.plugins.change.v1``. A former address of a repository of the catalog is read at its present
    one."""
    from vector_trading.services import plugin_install, plugin_packages

    found, doc = _install(
        typed, url=url, path=path, version=version, commit=commit, folder=folder,
        allow_yanked=allow_yanked, dry_run=dry_run, settings=settings, notice=notice,
        progress=progress,
    )  # fmt: skip
    if found.shape == "page":
        return plugin_install._change_doc(doc)
    if found.shape == "package":
        shown = plugin_packages.shown_name(str(doc["name"]), found.source)
    else:
        shown = shown_copy(str(doc["name"]), found.source)
    return {**doc, "display_name": shown}


def shown_copy(plugin_id: str, source: dict[str, Any]) -> str:
    """How a person reads a profile or a dataset installed from ``source``."""
    owner, name = names.split(plugin_id) or ("", plugin_id)
    return names.display_name(owner, name, lookup.official(owner, source))


def js_install(
    name: str,
    *,
    url: str | None,
    commit: str | None,
    path: str | None,
    folder: str | None,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
    check_url: Callable[[str], str],
) -> dict[str, Any]:
    """``vth plugins js-install`` from an address or a folder: ``install`` for a page alone, by its
    full id; ``vt.plugins.js.change.v1``."""
    from vector_trading.services.plugin_js_store import _host

    if "/" not in name:
        raise ConfigError(
            f"{rules._clean(name, 60)!r} is no plugin id in full: give the full id <owner>/<name>"
        )
    return _install(
        str(_host().canonical_id(name)), url=url, path=path, version=None, commit=commit,
        folder=folder, allow_yanked=False, dry_run=dry_run, settings=None, notice=notice,
        progress=progress, check_url=check_url, only="page",
    )[1]  # fmt: skip


def install_package(
    name: str,
    *,
    url: str | None,
    commit: str | None,
    path: str | None,
    folder: str | None,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """``install`` for a package alone, by its name; the document has no display name."""
    return _install(
        name, url=url, path=path, version=None, commit=commit, folder=folder, allow_yanked=False,
        dry_run=dry_run, settings=None, notice=notice, progress=progress, only="package",
    )[1]  # fmt: skip


# ---------------------------------------------------------------------- update


def follow(
    source: dict[str, Any],
    *,
    shown: str,
    installed: str,
    at: str | None,
    version: str | None,
    commit: str | None = None,
    allow_yanked: bool = False,
    head_may_hold: bool = False,
    works: Callable[[], bool] = lambda: True,
    check_url: Callable[[str], str] | None = None,
    notice: Notice,
    progress: Progress,
) -> Found | None:
    """What an update of ``shown`` takes: the recorded ``source`` read again (Behaviour of
    ``releases.choose_update``); ``None`` when it stays at ``installed``, which came from the commit
    ``at``. With ``head_may_hold`` an address without a release is read at its head also for a
    ``version``: the caller compares it. What does not work (``works``) is read again at its own
    commit."""
    if source.get("kind") == "folder":
        if commit is not None:
            raise ConfigError("--commit works only with a git URL")
        where = Path(str(source.get("path", "")))
        if not where.is_absolute() or not where.is_dir():
            raise ConfigError(
                f"the folder {rules._clean(str(where), 200)} is gone; install it again."
            )
        found = _look_local(where)
        if version not in (None, "latest", found.version):
            raise ConfigError(f"the source of {shown} holds {found.version}, not {version}")
        return found
    url = (check_url or _pm()._check_url)(lookup.address(str(source.get("url", ""))))
    folder = _entry_folder(source.get("folder"), installed)
    folder = releases.check_folder(folder) if folder else ""
    checked = rules._check_commit(commit) if commit is not None else None
    progress("resolve", 5.0, "checking git")
    rules._require_git(url)
    held = releases.read(url, folder)
    compared = version not in (None, "latest") and not held.tags
    if compared:
        if not head_may_hold:
            raise ConfigError(
                f"{shown} was not installed from the catalog, and {url} has no release (a tag such "
                f"as {release_tag('1.0.0', folder)}): --version and --allow-yanked have nothing to "
                "choose from"
            )
        version = None
    chosen = releases.choose_update(
        held, url, installed=installed, at=at, version=version, commit=checked,
        allow_yanked=allow_yanked,
    )  # fmt: skip
    if installed in held.yanked:
        notice(f"{shown} {installed} is yanked: its author took that release back")
    if chosen is None:
        notice(f"{url} has no release above {installed}")
    if chosen is None or (chosen.commit == at and not compared):
        if works():
            return None
        release = installed if installed in held.tags else None
        chosen = releases.Chosen(str(at), release, "commit")
    if chosen.by == "head":
        notice(_no_release(url, folder, held))
    return _look(url, folder, chosen)
