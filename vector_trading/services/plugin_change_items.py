"""The click changes of a Python package, a market profile and a dataset (Spec 41 section 16 as
changed by CCR-41-11): only for a paired page (``plugin_ui_session``), with the plan, the
recheck and the job of ``plugin_changes``.

``prepare`` is the ``--dry-run`` of ``vth plugins install <id> --version V`` (an install or an
update) or reads what is installed (a removal). ``work`` runs the same service functions as the
terminal for the reviewed catalog line only: the version line (its folder and its commit) must be
the one the review showed, the repository of a profile or dataset version that names no commit must
still be at the reviewed one, and a removal must find the reviewed version installed.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
from collections.abc import Callable, Sequence
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services import plugin_install, plugin_packages, plugin_readme_store
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_change_rules import (
    PYTHON_KINDS,
    Refused,
    config_refusal,
    forbid,
)
from vector_trading.services.plugin_install import Item
from vector_trading.services.plugin_sources.base import PluginSource
from vector_trading.services.settings import Settings

__all__ = ["fingerprint", "line_moved", "prepare", "recheck", "refuse_python_here", "work"]

Progress = Callable[..., None]
Notice = Callable[[str], None]


def _quiet(*_args: Any, **_kwargs: Any) -> None:
    return None


def _family(kind: str) -> str:
    """``python`` for every package kind, else the kind itself."""
    return "python" if kind in PYTHON_KINDS else kind


def refuse_python_here() -> None:
    """The desktop bundle cannot run pip, and Windows installs packages by hand."""
    from vector_trading.services import plugin_manager as pm

    if pm._install_mode() == "frozen_sidecar":
        raise Refused("UNAVAILABLE", "frozen_bundle", "the desktop bundle cannot run pip")
    if os.name == "nt":
        raise Refused("UNAVAILABLE", "windows_python", "install packages with pip by hand")


def fingerprint(item: Item, version: str) -> str:
    """The digest of the catalog line of ``version``: its locator and yank flag."""
    chosen = next(v for v in item.entry.versions if v.version == version)
    text = repr((item.id, item.entry.kind, item.entry.folder, chosen))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _find(name: str, kind: str, sources: Sequence[PluginSource]) -> Item:
    from vector_trading.services.plugin_sources.base import CatalogUnavailable

    try:
        item = plugin_install.find_item(name, list(sources))
    except CatalogUnavailable as exc:
        raise Refused("UNAVAILABLE", "catalog_unavailable", rules._clean(str(exc), 300)) from None
    except ConfigError as exc:
        raise Refused("NOT_FOUND", "unknown_plugin", rules._clean(str(exc), 300)) from None
    if _family(item.entry.kind) != _family(kind) or (kind not in ("python", item.entry.kind)):
        raise Refused("INVALID", "bad_request", f"{item.id} is a {item.entry.kind} item")
    return item


def _choose(item: Item, version: str, allow_yanked: bool) -> Any:
    wanted = None if version == "latest" else version
    try:
        chosen = item.entry.resolve(wanted)
    except ConfigError as exc:
        raise Refused("NOT_FOUND", "unknown_version", rules._clean(str(exc), 300)) from None
    if chosen.yanked and not allow_yanked:
        raise forbid(
            "yanked_not_allowed", f"{item.id} {chosen.version} is yanked; choose it on purpose"
        )
    return chosen


def _installed(name: str, kind: str) -> tuple[str, str, str | None, bool]:
    """``(kind, key, version, pinned)`` of what is installed under ``name``; ``unknown_plugin``
    when nothing of ``kind``'s family is."""
    try:
        found, key = plugin_install._installed_kind(name)
    except ConfigError:
        found, key = "", ""
    if found != _family(kind):
        raise Refused("NOT_FOUND", "unknown_plugin", f"{name} is not installed as a {kind} item")
    if found == "python":
        from vector_trading.services import plugin_manager as pm
        from vector_trading.services import plugin_pins

        dist = pm._distribution(key)
        if dist is None:
            raise Refused("NOT_FOUND", "unknown_plugin", f"{name} is not installed")
        pin = plugin_pins.pinned(plugin_packages.identity(key).id)
        return found, key, str(dist.version), pin is not None
    from vector_trading.services import plugin_datasets, plugin_profiles

    module: Any = plugin_profiles if found == "profile" else plugin_datasets
    record = module.record_of(key) or {}
    return found, key, record.get("version"), bool(record.get("pinned"))


def _manifest_hosts(manifest: Any) -> dict[str, list[str]]:
    held = manifest if isinstance(manifest, dict) else {}
    hosts = held.get("hosts") or []
    credentials = held.get("credentials") or []
    return {
        "permissions": [],
        "hosts": [str(h) for h in hosts][:50],
        "credentials": [str(c) for c in credentials][:50],
    }


def prepare(
    request: dict[str, Any], settings: Settings, sources: Sequence[PluginSource]
) -> dict[str, Any]:
    """The keyword fields of the plan of ``request`` (``ChangeService._plan``)."""
    kind, action, name = request["kind"], request["action"], request["name"]
    if kind in PYTHON_KINDS:
        refuse_python_here()
    if action == "use":
        raise Refused("INVALID", "bad_request", "use is a JS plugin's rollback; install a version")
    if action == "remove":
        found, key, version, _pinned = _installed(name, kind)
        return {
            "kind": found, "plugin_id": key, "from_version": version, "to_version": None,
            "commit": None, "source_url": None, "manifest": None, "old": None, "line": None,
        }  # fmt: skip
    pinned = False
    if action == "update":
        _found, _key, _version, pinned = _installed(name, kind)
        if pinned and request["version"] == "latest":
            raise Refused("INVALID", "pinned", f"{name} is pinned: name a version")
    item = _find(name, kind, sources)
    chosen = _choose(item, request["version"], request["allow_yanked"])
    try:
        doc = _run(item, chosen, settings, action, dry_run=True, progress=_quiet)
    except ConfigError as exc:
        raise config_refusal(exc) from None
    before = doc.get("before") or {}
    commit = chosen.commit or (doc.get("after") or {}).get("commit")
    return {
        "kind": item.entry.kind, "plugin_id": item.id, "from_version": before.get("version"),
        "to_version": chosen.version, "commit": commit, "source_url": item.source.url,
        "manifest": doc.get("manifest"), "old": None, "yanked": chosen.yanked,
        "line": fingerprint(item, chosen.version), "widened": _manifest_hosts(doc.get("manifest")),
    }  # fmt: skip


def _run(
    item: Item,
    chosen: Any,
    settings: Settings,
    action: str,
    *,
    dry_run: bool,
    progress: Progress,
    notice: Notice = _quiet,
    cancel: Any = None,
) -> dict[str, Any]:
    """The install front's call for ``item`` at ``chosen`` (``plugin_install.install``);
    ``cancel`` stops a dataset's download at its next request."""
    kind = item.entry.kind
    if kind in plugin_packages.PACKAGE_KINDS:
        package = plugin_packages.Package(item.source, item.catalog, item.listing)
        return plugin_packages.install_package(
            package, chosen, dry_run=dry_run, notice=notice, progress=progress
        )
    if kind == "profile":
        from vector_trading.services import plugin_profiles

        progress("inspect", 15.0, "reading profile.yaml")
        return plugin_profiles.install_profile(
            item, chosen, settings=settings, dry_run=dry_run, notice=notice, action=action
        )
    if kind == "dataset":
        from vector_trading.services import plugin_datasets

        return plugin_datasets.install_dataset(
            item, chosen, settings=settings, dry_run=dry_run, notice=notice, progress=progress,
            action=action, cancel=cancel,
        )  # fmt: skip
    raise Refused("INVALID", "bad_request", f"{item.id} is a {kind} item")


def line_moved(plan: Any) -> Refused:
    """The refusal of a plan whose catalog line is no longer the reviewed one."""
    return forbid(
        "commit_moved",
        f"the catalog line of {plan.plugin_id} {plan.to_version} changed after the review; "
        "nothing was changed: review it again",
    )


def _current(plan: Any, sources: Sequence[PluginSource]) -> Item:
    """The catalog item of ``plan`` as the newest catalog holds it, its line unchanged."""
    item = _find(plan.plugin_id, plan.kind, sources)
    _choose(item, str(plan.to_version), plan.allow_yanked)
    if fingerprint(item, str(plan.to_version)) != plan.line:
        raise line_moved(plan)
    return item


def recheck(plan: Any, sources: Sequence[PluginSource]) -> None:
    """The plan still holds: the newest catalog line is the reviewed one, and for a profile or a
    dataset version without a commit so is the repository head."""
    if plan.action == "remove":
        _found, _key, version, _pinned = _installed(plan.plugin_id, plan.kind)
        if version != plan.from_version:
            raise forbid("state_moved", f"{plan.plugin_id} changed after the review")
        return
    from vector_trading.services.plugin_sources.base import CatalogUnavailable

    for source in sources:  # the newest catalog, at most one read a minute
        with contextlib.suppress(CatalogUnavailable):
            source.catalog(refresh=True)
    item = _current(plan, sources)
    if item.entry.version(str(plan.to_version)).commit is not None:
        return  # the line names the release; a later commit of the repository changes nothing
    from vector_trading.errors import DataError

    try:
        head = rules._resolve_head(plugin_packages.git_url(item.source))
    except (ConfigError, DataError) as exc:
        raise Refused("UNAVAILABLE", "source_unavailable", rules._clean(str(exc), 300)) from None
    if head != plan.commit:
        raise forbid(
            "commit_moved",
            f"the repository moved from {plan.commit} to {head} after the review; nothing was "
            "changed: review it again",
        )


def work(
    plan: Any,
    settings: Settings,
    sources: Sequence[PluginSource],
    progress: Progress,
    *,
    notice: Notice = _quiet,
    cancel: Any = None,
) -> dict[str, Any]:
    """Run ``plan``: the reviewed version of the reviewed line, or the removal."""
    if plan.action == "remove":
        return plugin_install.remove(
            plan.plugin_id, settings=settings, notice=notice, progress=progress
        )
    item = _current(plan, sources)
    chosen = next(v for v in item.entry.versions if v.version == plan.to_version)
    if chosen.commit is not None and chosen.commit != plan.commit:
        raise ConfigError(f"{plan.plugin_id} {plan.to_version} is not at the reviewed commit")
    with plugin_readme_store.reading():
        document = _run(
            item, chosen, settings, plan.action, dry_run=False, progress=progress, notice=notice,
            cancel=cancel,
        )  # fmt: skip
        return plugin_readme_store.keep_change(document, notice)


def pin(request: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """``changePinResponse`` of a package, profile or dataset."""
    kind, name, version = request["kind"], request["name"], request["version"]
    found, key, _current_version, _pinned = _installed(name, kind)
    try:
        plugin_install.pin(
            name, version, settings=settings, unpin=version is None, notice=_quiet,
            progress=_quiet,
        )  # fmt: skip
    except ConfigError as exc:
        raise config_refusal(exc) from None
    _found, _key, now, pinned = _installed(name, kind)
    return {"kind": found, "name": key, "pinned": pinned, "version": now}
