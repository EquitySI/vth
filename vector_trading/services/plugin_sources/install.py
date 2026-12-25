"""``vth plugins js-install <id> [--version V]``: install a JS plugin by id from a catalog.

The id is looked up in the catalog of the shipped sources, ``latest`` (or no version) resolves to
the catalog's latest, and the folder of that version is read by the source's ``stage`` (git over
https, anonymous) at the commit of its release, or at the repository's head for a version without a
commit. It then goes through the installer's own
``stage`` and ``place`` of ``services.plugin_js_versions``, under the plugin lock, so every install
check, the version store and the record of where the files came from are the ones of any other
install.

Refused: an item that is not a JS plugin; a yanked ``latest``; a folder whose manifest is not the
version the catalog lists, or for ``latest`` not the ``runtime`` its line states; and a version
that is installed from other files than the catalog holds now (a released folder is immutable). A
version that is installed from the same files is only made current. A stale catalog still
installs: the files are read from git, not from the catalog, and checked as for any install.

``stage_from_catalog`` is that read and those checks alone, so ``js-update`` of a plugin installed
from a catalog takes its next version through the same stage, size cap and rules.
"""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.release import other_version
from vector_trading.services import plugin_js_versions as versions
from vector_trading.services.plugin_js_store import (
    Notice,
    Progress,
    _doc,
    _drop_review,
    _host,
    _names_of,
    _root,
    _state,
)
from vector_trading.services.plugin_sources.base import PluginSource
from vector_trading.services.plugin_sources.lookup import find_item

__all__ = ["js_install_from_catalog", "stage_from_catalog"]


def _installed_content(plugin_id: str, version: str) -> str | None:
    """The ``content`` the record of an installed version holds; ``None`` when that version is
    not installed from a catalog."""
    host = _host()
    base = host.plugin_folder(_root(), plugin_id)
    directory = base / version
    if not (directory.is_dir() and not directory.is_symlink()):
        return None
    record = host.read_record(directory)
    source = record["source"] if record else None
    content = source.get("content") if isinstance(source, dict) else None
    return content if isinstance(content, str) else None


@contextlib.contextmanager
def stage_from_catalog(
    plugin_id: str,
    version: str | None,
    *,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> Iterator[tuple[versions.StagedVersion, bool]]:
    """Read ``version`` (``None`` for the catalog's latest) of ``plugin_id`` from the first source
    that holds it and stage it with every install check. Yields the staged version and whether
    that version is installed already from the same files. The caller holds ``plugin_lock``."""
    progress("resolve", 5.0, "reading the catalog")
    found = find_item(plugin_id, sources)
    entry = found.listing.entry
    if entry.kind != "js":
        raise ConfigError(
            f"{plugin_id} is a {entry.kind} package, not a JS plugin: install it with "
            "vth plugins install"
        )
    chosen = entry.resolve(version)
    if version is None and chosen.yanked:
        raise ConfigError(
            f"the latest version of {plugin_id}, {chosen.version}, is yanked: name a version "
            "with --version"
        )
    if chosen.yanked:
        notice(f"{plugin_id} {chosen.version} is yanked: you named it, so it is installed")
    notice(f"source: {found.source.id} {found.source.url}")
    if found.catalog.offline:
        notice(f"the catalog is {found.catalog.as_of}; the files are read from git")
    progress("inspect", 20.0, "reading the folder")
    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    into = Path(tempfile.mkdtemp(prefix=".stage-src-", dir=root))
    try:
        folder = found.source.stage(found.listing, chosen.version, into)
        record = {
            "kind": "catalog", "id": found.source.id, "url": found.source.url,
            "index_commit": folder.revision, "content": folder.content_id,
        }  # fmt: skip
        with versions.stage(
            plugin_id, path=folder.path, commit=folder.revision, source=record
        ) as staged:
            manifest = staged.manifest
            if manifest.version != chosen.version and chosen.commit is not None:
                raise other_version(plugin_id, chosen.version, chosen.commit, manifest.version)
            if manifest.version != chosen.version:
                raise ConfigError(
                    f"the folder of {plugin_id} {chosen.version} holds version {manifest.version}"
                )
            if chosen.version == entry.latest and manifest.runtime != entry.runtime:
                raise ConfigError(
                    f"the catalog line of {plugin_id} says runtime {entry.runtime}, but the "
                    f"manifest of {chosen.version} says {manifest.runtime}: nothing was changed"
                )
            notice(f"title: {manifest.title}")
            notice(f"version: {manifest.version}")
            notice(f"permissions: {', '.join(manifest.permissions) or 'none'}")
            notice(f"connect: {', '.join(manifest.connect) or 'none'}")
            notice(f"sends: {manifest.sends}")
            have = _installed_content(plugin_id, chosen.version)
            if have is not None and have != folder.content_id:
                raise ConfigError(
                    f"{plugin_id} {chosen.version} is installed from other files than the "
                    "catalog holds now; a released version never changes: nothing was changed"
                )
            yield staged, have is not None
    finally:
        shutil.rmtree(into, ignore_errors=True)


def js_install_from_catalog(
    plugin: str,
    version: str | None,
    *,
    dry_run: bool = False,
    notice: Notice,
    progress: Progress,
    sources: Sequence[PluginSource] | None = None,
) -> dict[str, Any]:
    """Install ``plugin`` (what a person typed, read by the name rule over the lines of the
    catalog) at ``version`` (``None`` or ``"latest"`` for the catalog's latest) and make it current;
    ``vt.plugins.js.change.v1``. A dry run reads and checks everything and changes nothing."""
    found = find_item(plugin, sources, command="js-install", notice=notice)
    plugin_id = found.listing.id
    wanted = None if version in (None, "latest") else versions._check_version(str(version))
    with (
        versions.plugin_lock(),
        stage_from_catalog(
            plugin_id, wanted, notice=notice, progress=progress, sources=sources
        ) as (staged, installed),
    ):
        if dry_run:
            state = _state(plugin_id)
            return _doc(
                "js-install", plugin_id, state, None, "dry_run", staged.manifest,
                shown=_names_of(plugin_id, staged.source)[0],
            )  # fmt: skip
        progress("install", 60.0, "copying")
        if installed:
            done = versions._switch(
                    plugin_id, staged.manifest.version, pin=None, action="js-install",
                    notice=notice,
                )  # fmt: skip
        else:
            done = versions.place(staged, action="js-install", notice=notice)
    _drop_review(plugin_id)
    return done
