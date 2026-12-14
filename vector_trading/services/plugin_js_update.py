"""``vth plugins js-update``: read again the source the current version of a JS plugin came from
and, when it holds another version, make it current (Spec 41 section 8.2).

The old version stays for ``js-use``. A new permission or ``connect`` origin changes nothing until
``--accept-changes``. A pinned plugin is refused unless ``--to`` names the version. It reaches the
network only for a git source, with the git of Spec 37 section 7 against the URL the install
recorded, which is checked again as a typed URL is.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import version_key
from vector_trading.services.plugin_js_store import (
    Notice,
    Progress,
    _host,
    _manifest_of,
    _root,
    _state,
)
from vector_trading.services.plugin_js_versions import (
    _announce_diff,
    _check_version,
    _doc,
    _folder_of,
    _manifest_diff,
    _pid,
    _pj,
    _widens,
    place,
    plugin_lock,
    stage,
)
from vector_trading.services.plugin_sources import _check_url, _clean, _require_git, _resolve_head

__all__ = ["js_update"]


def _source_of_update(name: str, record: dict[str, Any] | None) -> dict[str, Any]:
    """The arguments of ``stage`` that read again what the current version came from."""
    if record is None:
        raise ConfigError(f"{name} has no record of where it came from; install it again.")
    source = record["source"]
    kind = source.get("kind")
    if kind == "git":
        url = _check_url(str(source.get("url", "")))
        return {"url": url, "folder": _pj()._check_name(str(source.get("folder", "")))}
    if kind == "folder":
        where = Path(str(source.get("path", "")))
        if not where.is_absolute() or not where.is_dir():
            raise ConfigError(f"the folder {_clean(str(where), 200)} is gone; install it again.")
        return {"path": where}
    raise ConfigError(
        f"{name} was installed from a {_clean(str(kind), 20)} source: it is updated from there, "
        "not from a folder or a repository."
    )


def _update_one(
    name: str, to: str | None, accept_changes: bool, notice: Notice, progress: Progress
) -> dict[str, Any]:
    pj, host = _pj(), _host()
    base = _folder_of(name)
    found = host.layout(base)
    if found.directory is None:
        raise ConfigError(f"{name} is not installed: {found.error or 'no files are installed.'}")
    if found.pinned and to is None:
        raise ConfigError(
            f"{name} is pinned to {found.current}: run js-unpin {name}, or name the version "
            "with --to"
        )
    if to is not None:
        _check_version(to)
    args = _source_of_update(name, found.record)
    before = _state(name)
    previous = _manifest_of(name)
    progress("resolve", 5.0, "checking git")
    if "url" in args:
        _require_git(args["url"])
        args["commit"] = _resolve_head(args["url"])
    progress("inspect", 20.0, "reading the source")
    with stage(name, **args) as staged:
        pj._announce(
            name, args.get("url"), args.get("commit"), args.get("path"), args.get("folder"),
            staged.manifest, staged.checks, notice,
        )  # fmt: skip
        version = staged.manifest.version
        if to is not None and version != to:
            raise ConfigError(f"the source of {name} holds {version}, not {to}")
        current = str(found.current)
        both = host.valid_version(version) and host.valid_version(current)
        if both and to is None and version_key(version) < version_key(current):
            raise ConfigError(
                f"the source of {name} holds {version}, which is older than {current}: "
                "name it with --to to go back to it"
            )
        diff = _manifest_diff(previous, staged.manifest)
        after = {"version": version, "commit": staged.commit}
        if version == current and (staged.commit == (found.commit if "url" in args else None)):
            return _doc("js-update", name, before, before, "unchanged", staged.manifest, diff=diff)
        _announce_diff(diff, notice)
        if _widens(diff) and not accept_changes:
            notice(
                "nothing was changed: this update adds a permission or a place to connect; "
                "run it again with --accept-changes to take it"
            )
            return _doc(
                "js-update", name, before, after, "needs_accept", staged.manifest, diff=diff
            )
        progress("install", 60.0, "copying")
        return place(staged, action="js-update", notice=notice)


def js_update(
    name: str | None,
    *,
    to: str | None,
    accept_changes: bool,
    notice: Notice,
    progress: Progress,
    emit: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """``vth plugins js-update``: read again the source the current version came from and, when
    it holds another version, make it current; the old version stays for ``js-use``. A new
    permission or ``connect`` origin changes nothing until ``accept_changes``. A pinned plugin is
    refused unless ``to`` names the version. Without a name every plugin that is not pinned is
    updated and the result lists one document per plugin (``emit`` gets each as it is done)."""
    if name is not None:
        name = _pid(name)
        with plugin_lock():
            return _update_one(name, to, accept_changes, notice, progress)
    if to is not None:
        raise ConfigError("--to names one plugin; give its name")
    items: list[dict[str, Any]] = []
    with plugin_lock():
        host = _host()
        for plugin, found, _row in host.plugin_rows(_root()):
            if found.pinned:
                continue
            try:
                doc = _update_one(plugin, None, accept_changes, notice, progress)
            except ConfigError as exc:
                doc = _doc("js-update", plugin, _state(plugin), None, "unchanged", None,
                           error=_clean(str(exc), 500))  # fmt: skip
            items.append(doc)
            if emit is not None:
                emit(doc)
    return {"items": items}
