"""What the manifest of one version says for the page of a plugin (Spec 41 section 15.6).

``needs`` are the hosts, the permissions, the credentials and the sentence of what is sent, as the
author wrote them in the manifest of that version, ``recipe`` the downloads of a dataset recipe and
``execution_profile`` the values and the rules of an execution profile. The catalog line has the
hosts and the permissions of the latest version only. A market profile is a file of settings: none
of its files is read for this. The file is **untrusted text**: one that is missing, too large or
does not parse gives ``None``, never an error, so the rest of the page is still shown.

``read_facts`` reads the manifest at the release from the source, ``kept_facts`` the one that was
kept with an installed plugin (``plugin_readme_store``), which asks no host. The file of an
execution profile that is installed is read from where it is stored, by both."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import release
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.services.plugin_sources.base import FileMissing, Listing, PluginSource

__all__ = [
    "MANIFEST_BYTES",
    "away_facts",
    "facts_of",
    "kept_facts",
    "kept_harness",
    "manifests",
    "offline_facts",
    "read_facts",
    "stored_facts",
]

#: The most bytes of a manifest that are read for the page: as many as of a README.
MANIFEST_BYTES: Final = 128_000
#: The shapes whose manifest is read for what they need; a profile of either kind needs nothing.
_READ: Final[tuple[release.Shape, ...]] = ("page", "recipe", "package")


def manifests(folder: str) -> dict[str, str]:
    """The manifests a plugin may have, by their path from its own folder, and the name each is
    kept under. ``folder`` is the one an install reads: a version folder at its end is looked in,
    and its manifest is kept without that folder."""
    last = folder.rpartition("/")[2]
    names = [release.MANIFEST_OF[shape] for shape in _READ]
    if not release.VERSION.fullmatch(last):
        return {name: name for name in names}
    return {f"{last}/{(name := path.rpartition('/')[2])}": name for path in names}


def facts_of(kind: str, raw: bytes | None, *, src: bool) -> dict[str, Any]:
    """``needs``, ``{hosts, permissions, credentials, sends}``, of a plugin of the catalog ``kind``
    from the bytes of its manifest, and the ``recipe`` of a dataset recipe
    (``plugin_datasets.recipe_rows``), ``None`` for any other kind; ``src`` says it is the file of a
    release's ``src/``. Both are ``None`` when there is no such file here or it breaks a rule, as a
    recipe does whose data source is not installed. ``execution_profile`` is ``None`` here: it is of
    one version, which ``read_facts`` and ``stored_facts`` know."""
    shape = release.shape_of(kind)
    needs: dict[str, Any] = {"hosts": [], "permissions": [], "credentials": [], "sends": ""}
    if shape in ("profile", "execution-profile"):
        return {"needs": needs, "recipe": None, "execution_profile": None}
    if raw is None or len(raw) > MANIFEST_BYTES:
        return {"needs": None, "recipe": None, "execution_profile": None}
    rows: dict[str, Any] | None = None
    try:
        text = raw.decode("utf-8")
        if shape == "page":
            page = parse_js_manifest(text)
            found = {"hosts": page.connect, "permissions": page.permissions, "sends": page.sends}
        elif shape == "recipe":
            from vector_trading.services import plugin_datasets

            recipe = plugin_datasets.check_recipe(text, src=src)
            rows = plugin_datasets.recipe_rows(recipe)
            found = {"hosts": recipe.hosts, "sends": recipe.sends}
        else:
            package = parse_package_manifest(text)
            found = {
                "hosts": package.hosts, "credentials": package.credentials, "sends": package.sends,
            }  # fmt: skip
    except (ConfigError, DataError, ValueError, TypeError, RecursionError):
        # the text is anybody's: a list in place of a name is a TypeError
        return {"needs": None, "recipe": None, "execution_profile": None}
    return {
        "needs": needs | {k: v if isinstance(v, str) else list(v) for k, v in found.items()},
        "recipe": rows,
        "execution_profile": None,
    }


def offline_facts(kind: str) -> dict[str, Any]:
    """The facts of a plugin of ``kind`` whose manifest is not known: ``None`` but of a profile."""
    return facts_of(kind, None, src=False)


def stored_facts(kind: str, plugin_id: str, version: str) -> dict[str, Any] | None:
    """The key ``execution_profile`` of a version that is stored here, from its file as it is now;
    ``None`` for any other kind, and when the file is missing, changed or breaks a rule."""
    if kind != "execution-profile":
        return None
    from vector_trading.services import plugin_exec_profiles

    return plugin_exec_profiles.facts_at(plugin_id, version)


def _held(listing: Listing, version: str) -> tuple[bool, dict[str, Any] | None]:
    """Whether the release ``version`` of an execution profile is stored here, and its key."""
    if listing.entry.kind != "execution-profile":
        return False, None
    from vector_trading.services import plugin_exec_profiles

    record = plugin_exec_profiles.record_at(listing.id, version)
    if record is None or record["commit"] != listing.entry.version(version).commit:
        return False, None
    return True, plugin_exec_profiles.facts_at(listing.id, version)


def _execution_profile(
    source: PluginSource, listing: Listing, version: str
) -> dict[str, Any] | None:
    """The key ``execution_profile`` of ``version`` of the catalog: from the store when that release
    is installed, else from the file at its commit, which has to state that name and version."""
    from vector_trading.extensions.execution_profile_file import parse_execution_profile_file
    from vector_trading.services.execution.profiles import words

    stored, found = _held(listing, version)
    chosen = listing.entry.version(version)
    if stored or chosen.folder is None or chosen.commit is None:
        return found
    try:
        path = release.manifest_path("execution-profile", chosen.folder)
        raw = source.read_file(path, limit=MANIFEST_BYTES, commit=chosen.commit)
        profile = parse_execution_profile_file(raw, name=listing.entry.name, version=version)
    except (FileMissing, ConfigError, DataError):
        return None
    return words.document(profile)


def away_facts(listing: Listing, version: str) -> dict[str, Any]:
    """The facts of ``version`` while its source cannot be read: what is stored here."""
    return {
        **offline_facts(listing.entry.kind), "execution_profile": _held(listing, version)[1],
    }  # fmt: skip


def read_facts(source: PluginSource, listing: Listing, version: str) -> dict[str, Any]:
    """The facts of ``version``, from its manifest at the commit of its release: one file more from
    the host of ``source``, and none for a market profile."""
    entry = listing.entry
    chosen = entry.version(version)
    shape = release.shape_of(entry.kind)
    folder = entry.folder if chosen.folder is None and shape == "package" else chosen.folder
    if shape == "execution-profile":
        profile = _execution_profile(source, listing, version)
        return {**offline_facts(entry.kind), "execution_profile": profile}
    if shape == "profile" or folder is None:
        return offline_facts(entry.kind)
    at = {} if chosen.commit is None else {"commit": chosen.commit}
    try:
        path = release.manifest_path(shape, folder)
        raw = source.read_file(path, limit=MANIFEST_BYTES, **at)
    except (FileMissing, ConfigError, DataError):
        return offline_facts(entry.kind)
    return facts_of(entry.kind, raw, src=release.in_src(folder))


def _kept_manifest(kind: str, read: Callable[[str, int], bytes]) -> tuple[str, bytes] | None:
    """The name and the bytes of the manifest that was kept with an installed plugin."""
    path = release.MANIFEST_OF[release.shape_of(kind)]
    for name in dict.fromkeys((path, path.rpartition("/")[2])):
        try:
            return name, read(name, MANIFEST_BYTES)
        except (FileMissing, ConfigError, OSError):
            continue
    return None


def kept_facts(kind: str, read: Callable[[str, int], bytes]) -> dict[str, Any]:
    """The facts of an installed plugin from the files kept with it, which ``read`` reads.
    ``execution_profile`` is no kept file: ``stored_facts`` gives it."""
    kept = _kept_manifest(kind, read)
    if kept is None:
        return offline_facts(kind)
    return facts_of(kind, kept[1], src=kept[0].startswith(f"{release.SRC}/"))


def kept_harness(read: Callable[[str, int], bytes]) -> dict[str, Any] | None:
    """The table of a chat harness in the manifest kept with it, as a review has it
    (``manifest.harness``); ``None`` when it cannot be read. It is for the comparison of an update:
    the page of a plugin does not have it."""
    kept = _kept_manifest("harness", read)
    try:
        table = None if kept is None else parse_package_manifest(kept[1].decode("utf-8")).harness
    except (ConfigError, ValueError, TypeError, RecursionError):
        return None
    return None if table is None else table.to_dict()
