"""What the manifest of one version says for the page of a plugin (Spec 41 section 15.6).

``needs`` are the hosts, the permissions, the credentials and the sentence of what is sent, as the
author wrote them in the manifest of that version, and ``recipe`` the downloads of a dataset recipe.
The catalog line has the hosts and the permissions of the latest version only. A market profile is a
file of settings: none of its files is read for this. The file is **untrusted text**: one that is
missing, too large or does not parse gives ``None``, never an error, so the rest of the page is
still shown.

``read_facts`` reads the manifest at the release from the source, ``kept_facts`` the one that was
kept with an installed plugin (``plugin_readme_store``), which asks no host.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import release
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.services.plugin_sources.base import FileMissing, Listing, PluginSource

__all__ = [
    "MANIFEST_BYTES",
    "facts_of",
    "kept_facts",
    "manifests",
    "offline_facts",
    "read_facts",
]

#: The most bytes of a manifest that are read for the page: as many as of a README.
MANIFEST_BYTES: Final = 128_000
#: The shapes whose manifest is read; a profile needs nothing.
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
    recipe does whose data source is not installed."""
    shape = release.shape_of(kind)
    needs: dict[str, Any] = {"hosts": [], "permissions": [], "credentials": [], "sends": ""}
    if shape == "profile":
        return {"needs": needs, "recipe": None}
    if raw is None or len(raw) > MANIFEST_BYTES:
        return {"needs": None, "recipe": None}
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
        return {"needs": None, "recipe": None}
    return {
        "needs": needs | {k: v if isinstance(v, str) else list(v) for k, v in found.items()},
        "recipe": rows,
    }


def offline_facts(kind: str) -> dict[str, Any]:
    """The facts of a plugin of ``kind`` whose manifest is not known: ``None`` but of a profile."""
    return facts_of(kind, None, src=False)


def read_facts(source: PluginSource, listing: Listing, version: str) -> dict[str, Any]:
    """The facts of ``version``, from its manifest at the commit of its release: one file more from
    the host of ``source``, and none for a profile."""
    entry = listing.entry
    chosen = entry.version(version)
    shape = release.shape_of(entry.kind)
    folder = entry.folder if chosen.folder is None and shape == "package" else chosen.folder
    if shape == "profile" or folder is None:
        return offline_facts(entry.kind)
    at = {} if chosen.commit is None else {"commit": chosen.commit}
    try:
        path = release.manifest_path(shape, folder)
        raw = source.read_file(path, limit=MANIFEST_BYTES, **at)
    except (FileMissing, ConfigError, DataError):
        return offline_facts(entry.kind)
    return facts_of(entry.kind, raw, src=release.in_src(folder))


def kept_facts(kind: str, read: Callable[[str, int], bytes]) -> dict[str, Any]:
    """The facts of an installed plugin from the files kept with it, which ``read`` reads."""
    path = release.MANIFEST_OF[release.shape_of(kind)]
    for name in dict.fromkeys((path, path.rpartition("/")[2])):
        try:
            raw = read(name, MANIFEST_BYTES)
        except (FileMissing, ConfigError, OSError):
            continue
        return facts_of(kind, raw, src=name.startswith(f"{release.SRC}/"))
    return offline_facts(kind)
