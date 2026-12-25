"""``vth plugins js-update``: read again the source the current version of a JS plugin came from
and, when it holds another version, make it current (Spec 41 section 8.2). An address gives its
highest release above the current version, or the one ``--to`` names (``plugin_address.follow``).

The old version stays for ``js-use``. A new permission or ``connect`` origin changes nothing until
``--accept-changes``. A pinned plugin is refused unless ``--to`` names the version. It reaches the
network only for a git source, with the git of Spec 37 section 7 against the URL the install
recorded, which is checked again as a typed URL is, and for a catalog source, whose next version
(the catalog's latest, or ``--to``) is read and checked by the stage of an install by id.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable, Sequence
from typing import Any

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.catalog import version_key
from vector_trading.services import plugin_address
from vector_trading.services.plugin_js_store import (
    Notice,
    Progress,
    _announce_diff,
    _doc,
    _host,
    _manifest_diff,
    _manifest_of,
    _root,
    _shown,
    _state,
    _widens,
)
from vector_trading.services.plugin_js_versions import (
    StagedVersion,
    _check_version,
    _folder_of,
    _pid,
    _pj,
    _switch,
    place,
    plugin_lock,
    stage,
)
from vector_trading.services.plugin_sources import (
    _check_url,
    _clean,
    lookup,
    releases,
)
from vector_trading.services.plugin_sources.base import PluginSource
from vector_trading.services.plugin_sources.install import stage_from_catalog

__all__ = ["js_update"]


def _source_of_update(name: str, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """The recorded address or folder that the current version came from; ``None`` for a catalog,
    whose next version is read by ``stage_from_catalog``."""
    if record is None:
        raise ConfigError(f"{name} has no record of where it came from; install it again.")
    source: dict[str, Any] = record["source"]
    kind = source.get("kind")
    if kind == "catalog":
        return None
    if kind not in ("git", "folder"):
        raise ConfigError(
            f"{name} was installed from a {_clean(str(kind), 20)} source: it is updated from "
            "there, not from a folder or a repository."
        )
    return source


def _other_name(
    name: str,
    held: plugin_address.Found,
    address: Any,
    version: str | None,
    commit: str | None,
    allow_yanked: bool,
) -> ConfigError:
    """The refusal of a source whose page is not called ``name`` any more. It names the two commands
    that replace the plugin, from the ``address`` a person gave and at the ``version`` or ``commit``
    they named, unless an install from there would refuse the new name."""
    owner, old = _host().split_id(name)
    text = f"{_clean(held.where, 2200)} holds the plugin '{held.name}', not {old}"
    new = f"{owner}/{held.name}"
    if held.url is None:
        words = ["--path", str(held.path)]
    else:
        folder = str(held.source["folder"])
        try:
            releases.identify(held.url, folder, new, held.name, package=False)
        except ConfigError:
            return ConfigError(text)
        words = ["--url", _clean(str(address), 2048), *(["--folder", folder] if folder else [])]
        if commit is not None:
            words += ["--commit", commit]
        elif version is not None and held.chosen is not None and held.chosen.by == "release":
            words += ["--version", version, *(["--allow-yanked"] if allow_yanked else [])]
    return ConfigError(
        f"{text}. If it was renamed, run vth plugins remove {name} and then "
        f"vth plugins install {new} {shlex.join(words)}"
    )


def _update_one(
    name: str,
    to: str | None,
    accept_changes: bool,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
    *,
    commit: str | None = None,
    allow_yanked: bool = False,
) -> dict[str, Any]:
    if (renamed := lookup.renamed(name)) is not None:
        raise ConfigError(renamed)
    found = _host().layout(_folder_of(name))
    if found.directory is None:
        raise ConfigError(f"{name} is not installed: {found.error or 'no files are installed.'}")
    if found.pinned and to is None:
        # ``update`` and ``js-update`` both come here; each has its own option for the version
        raise ConfigError(
            f"{name} is pinned to {found.current}: name the version, with "
            f"vth plugins update {name} --version <version> or "
            f"vth plugins js-update {name} --to <version>, or take the pin off with "
            f"vth plugins unpin {name}"
        )
    wanted = None if to in (None, "latest") else _check_version(str(to))
    source = _source_of_update(name, found.record)
    before = _state(name)
    previous = _manifest_of(name)
    if source is None:
        if commit is not None or allow_yanked:
            raise ConfigError(
                "--commit and --allow-yanked work for a page from an address; for this one, name "
                "the version in vth plugins install"
            )
        with stage_from_catalog(
            name, wanted, notice=notice, progress=progress, sources=sources
        ) as (staged, installed):
            same = staged.manifest.version == str(found.current)
            return _take(name, staged, found, wanted, previous, before, same, installed,
                         accept_changes, notice, progress)  # fmt: skip
    held = plugin_address.follow(
        source, shown=name, installed=str(found.current), at=found.commit, version=wanted,
        commit=commit, allow_yanked=allow_yanked, head_may_hold=True, check_url=_check_url,
        notice=notice, progress=progress,
    )  # fmt: skip
    if held is None:
        return _doc("js-update", name, before, before, "unchanged", previous)
    if held.shape != "page":
        raise ConfigError(f"{held.where} holds a {held.shape}, not a page")
    if held.name != _host().split_id(name)[1]:
        raise _other_name(name, held, source.get("url"), wanted, commit, allow_yanked)
    progress("inspect", 20.0, "reading the source")
    args = plugin_address.stage_args(held)
    with stage(name, **args, source=held.source) as staged:
        _pj()._announce(_shown(name), *args.values(), staged.manifest, staged.checks, notice)
        same = staged.manifest.version == str(found.current) and (
            staged.commit == (found.commit if held.url is not None else None)
        )
        return _take(name, staged, found, wanted, previous, before, same, False,
                     accept_changes, notice, progress, named=commit is not None)  # fmt: skip


def _take(
    name: str,
    staged: StagedVersion,
    found: Any,
    to: str | None,
    previous: dict[str, Any] | None,
    before: dict[str, Any] | None,
    same: bool,
    installed: bool,
    accept_changes: bool,
    notice: Notice,
    progress: Progress,
    *,
    named: bool = False,
) -> dict[str, Any]:
    """Make the staged version current, unless it is the current one (``same``) or it widens what
    the plugin may do and ``accept_changes`` is not given. Only a version or a commit that a person
    named (``to``, ``named``) may be older than the current one. ``installed``: that version is in
    the store already from the same files, so it is only made current."""
    version = staged.manifest.version
    if to is not None and version != to:
        raise ConfigError(f"the source of {name} holds {version}, not {to}")
    current = str(found.current)
    both = _host().valid_version(version) and _host().valid_version(current)
    if both and to is None and not named and version_key(version) < version_key(current):
        raise ConfigError(
            f"the source of {name} holds {version}, which is older than {current}: to go back to "
            f"it, name the version, with vth plugins update {name} --version {version} or "
            f"vth plugins js-update {name} --to {version}"
        )
    diff = _manifest_diff(previous, staged.manifest)
    if same:
        return _doc("js-update", name, before, before, "unchanged", staged.manifest, diff=diff)
    _announce_diff(diff, notice)
    if _widens(diff) and not accept_changes:
        notice(
            "nothing was changed: this update adds a permission or a place to connect; "
            "run it again with --accept-changes to take it"
        )
        after = {"version": version, "commit": staged.commit}
        return _doc("js-update", name, before, after, "needs_accept", staged.manifest, diff=diff)
    progress("install", 60.0, "copying")
    if installed:
        return _switch(name, version, pin=None, action="js-update", notice=notice)
    return place(staged, action="js-update", notice=notice)


def js_update(
    name: str | None,
    *,
    to: str | None,
    accept_changes: bool,
    notice: Notice,
    progress: Progress,
    emit: Callable[[dict[str, Any]], None] | None = None,
    sources: Sequence[PluginSource] | None = None,
    commit: str | None = None,
    allow_yanked: bool = False,
) -> dict[str, Any]:
    """``vth plugins js-update``: read again the source the current version came from and, when
    it holds another version, make it current; the old version stays for ``js-use``. A new
    permission or ``connect`` origin changes nothing until ``accept_changes``. A pinned plugin is
    refused unless ``to`` names the version. Without a name every plugin that is not pinned is
    updated and the result lists one document per plugin (``emit`` gets each as it is done)."""
    if name is not None:
        name = _pid(name, "js-update", notice)
        with plugin_lock():
            return _update_one(
                name, to, accept_changes, notice, progress, sources, commit=commit,
                allow_yanked=allow_yanked,
            )  # fmt: skip
    if to is not None:
        raise ConfigError("--to names one plugin; give its name")
    items: list[dict[str, Any]] = []
    with plugin_lock():
        host = _host()
        for plugin, found, _row in host.plugin_rows(_root()):
            if found.pinned:
                continue
            try:
                doc = _update_one(plugin, None, accept_changes, notice, progress, sources)
            except (ConfigError, DataError) as exc:
                doc = _doc("js-update", plugin, _state(plugin), None, "unchanged", None,
                           error=_clean(str(exc), 500))  # fmt: skip
            items.append(doc)
            if emit is not None:
                emit(doc)
    return {"items": items}
