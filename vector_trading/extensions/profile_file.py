"""The ``profile.yaml`` of a catalog profile (Spec 41 section 17.3).

**``schema: vth.profile.v2``** is the file of a release in ``src/``: the ``version`` it is and the
``MarketProfile`` setup object under ``profile``, and nothing else (the README holds the text).
The two former files are read only for a release made from a version folder.

**Version 2** (``schema: vth.profile.v1``) holds the ``MarketProfile`` setup object of Spec 07
under ``profile``, of kind ``spot``, ``stock`` or ``future``, beside a markdown ``description``, a
``changelog`` and optional ``assets``. **Version 1** (no ``schema``) is the simplest ``spot``
profile alone. The core's own loader (``vth profiles validate``) checks the setup object before
anything is installed. The module is pure: text and bytes in, no disk, no network.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions.contracts import SHOT_MAX_BYTES
from vector_trading.extensions.images import check_image
from vector_trading.extensions.readme import (
    BUILT_IN_ID,
    ImageRef,
    _changelog,
    _distinct,
    _entry_fail,
    _entry_image,
    check_markdown,
)
from vector_trading.extensions.release import VERSION
from vector_trading.lazy import yaml

__all__ = [
    "PROFILE_KINDS",
    "PROFILE_SCHEMA",
    "PROFILE_SCHEMA_V2",
    "ProfileFile",
    "check_profile_version",
    "parse_profile_file",
]

_STOCK_FUTURE = frozenset((
    "settlement_days", "sell_tax_bps", "contract_multiplier", "initial_margin_pct",
    "maintenance_margin_pct", "fee_per_contract", "at_expiry",
))  # fmt: skip
#: The ``schema`` of a version 2 ``profile.yaml``.
PROFILE_SCHEMA: Final = "vth.profile.v1"
#: The ``schema`` of the ``src/profile.yaml`` of a release, which states its version.
PROFILE_SCHEMA_V2: Final = "vth.profile.v2"
#: The ``kind`` of ``MarketProfile`` a catalog profile may have (Spec 07 section 2.6).
PROFILE_KINDS: Final = ("spot", "stock", "future")
_PROFILE_FILE_KEYS = frozenset({"schema", "profile", "description", "changelog", "assets"})
_RELEASE_KEYS = frozenset({"schema", "version", "profile"})
_PROFILE_ASSET_MAX_BYTES: Final = SHOT_MAX_BYTES
_PROFILE_ASSETS_MAX: Final = 8


@dataclass(frozen=True)
class ProfileFile:
    """A ``profile.yaml``: ``market_id``, the ``MarketProfile`` kind, the setup object as the text
    the core's loader reads and the profiles folder gets, and (version 2) the description, change
    log and assets. A version 1 file has no ``schema``: its setup is the whole file. ``version``
    is the one a ``vth.profile.v2`` file states; the former files state none."""

    market_id: str
    kind: str
    setup: str
    description: str | None = None
    changelog: dict[str, str] | None = None
    assets: tuple[ImageRef, ...] = ()
    version: str | None = None


def _profile_v1(document: dict[str, Any], text: str) -> ProfileFile:
    """A version 1 ``profile.yaml``: the simplest ``spot`` profile alone."""
    if "extends" in document:
        raise _entry_fail("a catalog profile is self-contained: extends is not allowed.")
    if document.get("kind", "spot") != "spot":
        raise _entry_fail(
            f"a profile.yaml with no schema is kind spot; a stock or future profile names "
            f"schema: {PROFILE_SCHEMA} and puts its fields under profile."
        )
    extra = sorted(_STOCK_FUTURE & set(document))
    if extra:
        raise _entry_fail(f"profile.yaml has stock or future fields: {', '.join(extra)}.")
    market = document.get("market_id")
    if not isinstance(market, str) or not BUILT_IN_ID.fullmatch(market):
        raise _entry_fail("profile.yaml needs a market_id of [a-z0-9_] (Spec 07 section 2.1).")
    return ProfileFile(market, "spot", text)


def _profile_assets(raw: Any) -> tuple[ImageRef, ...]:
    if not isinstance(raw, list) or len(raw) > _PROFILE_ASSETS_MAX:
        raise _entry_fail(f"profile.yaml assets must be a list of at most {_PROFILE_ASSETS_MAX}.")
    out = tuple(_entry_image(item, f"assets[{n}]") for n, item in enumerate(raw))
    _distinct(out)
    return out


def _setup(document: dict[str, Any]) -> tuple[str, str, str]:
    """``(market_id, kind, setup)`` of the setup object under ``profile``, as YAML text."""
    setup = document["profile"]
    if not isinstance(setup, dict) or not setup:
        raise _entry_fail("profile.yaml profile must be the MarketProfile setup object.")
    if "extends" in setup:
        raise _entry_fail("a catalog profile is self-contained: extends is not allowed.")
    kind = setup.get("kind", "spot")
    if kind not in PROFILE_KINDS:
        raise _entry_fail(
            f"profile kind must be one of {', '.join(PROFILE_KINDS)}; found {kind!r}."
        )
    market = setup.get("market_id")
    if not isinstance(market, str) or not BUILT_IN_ID.fullmatch(market):
        raise _entry_fail("profile.yaml needs a market_id of [a-z0-9_] (Spec 07 section 2.1).")
    return market, str(kind), yaml.safe_dump(setup, sort_keys=False, allow_unicode=True)


def _keys(document: dict[str, Any], known: frozenset[str], required: frozenset[str]) -> None:
    extra = sorted(str(k) for k in set(document) - known)
    missing = sorted(required - set(document))
    if extra or missing:
        raise _entry_fail(
            "profile.yaml "
            + (f"has unknown key {', '.join(extra)}. " if extra else "")
            + (f"is missing {', '.join(missing)}." if missing else "")
        )


def _release(document: dict[str, Any]) -> ProfileFile:
    """The ``src/profile.yaml`` of a release: exactly ``schema``, ``version`` and ``profile``."""
    if document.get("schema") != PROFILE_SCHEMA_V2:
        raise ConfigError(
            f"src/profile.yaml must state its version: use schema {PROFILE_SCHEMA_V2}"
        )
    _keys(document, _RELEASE_KEYS, _RELEASE_KEYS)
    version = document["version"]
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise _entry_fail(f"profile.yaml version {version!r} must look like 1.0.0 or 1.0.0-rc.1.")
    market, kind, setup = _setup(document)
    return ProfileFile(market, kind, setup, version=version)


def parse_profile_file(text: str, *, src: bool = False) -> ProfileFile:
    """The ``ProfileFile`` of a catalog ``profile.yaml`` (Spec 41 section 17.3).

    With ``src`` the file is the ``src/profile.yaml`` of a release: ``schema: vth.profile.v2`` with
    exactly ``schema``, ``version`` and ``profile``; the former files below state no version and
    are refused there. Without it the file is that of a version folder:

    **Version 2** (``schema: vth.profile.v1``): ``profile`` is the ``MarketProfile`` setup object
    of Spec 07 (its fields, of kind ``spot``, ``stock`` or ``future``; no ``extends``: it is
    self-contained), ``description`` is markdown that may show the files of ``assets`` and nothing
    else, ``changelog`` maps each version to its note and ``assets`` (optional) lists
    ``{file, alt}`` images of the version's ``assets/`` folder. Any other key is refused. The
    fields of the setup object are the core's own loader's to check (``vth profiles validate``),
    which runs before anything is installed.

    **Version 1** (no ``schema``): the simplest ``spot`` profile, a mapping with no ``extends`` and
    none of the ``stock`` or ``future`` fields."""
    try:
        document = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError) as exc:  # a date that does not exist is a ValueError
        raise _entry_fail(f"profile.yaml is not valid YAML ({exc}).") from exc
    except RecursionError as exc:
        raise _entry_fail("profile.yaml is nested too deeply.") from exc
    if not isinstance(document, dict):
        raise _entry_fail("profile.yaml must be a mapping.")
    if src:
        return _release(document)
    if "schema" not in document:
        return _profile_v1(document, text)
    if document["schema"] != PROFILE_SCHEMA:
        raise _entry_fail(f"profile.yaml schema must be {PROFILE_SCHEMA!r}.")
    _keys(document, _PROFILE_FILE_KEYS, frozenset({"profile", "description", "changelog"}))
    market, kind, setup = _setup(document)
    assets = _profile_assets(document.get("assets", []))
    files = {asset.file for asset in assets}
    description = check_markdown(_entry_fail, "description", document["description"], files)
    changelog = _changelog(_entry_fail, document["changelog"], "changelog")
    return ProfileFile(market, kind, setup, description, changelog, assets)


def check_profile_version(text: str, version: str, files: Mapping[str, bytes]) -> ProfileFile:
    """``parse_profile_file`` of a version folder: a version 2 file has a change log note for
    ``version`` and every asset it names is an image of the folder (``files``, relative to it),
    at most 400 KB; ``assets/`` holds nothing it does not name."""
    found = parse_profile_file(text)
    if found.changelog is not None and version not in found.changelog:
        raise _entry_fail(f"profile.yaml changelog has no note for {version}.")
    named = {asset.file for asset in found.assets}
    for name in sorted(named):
        if name not in files:
            raise _entry_fail(f"{version}/{name} is named by profile.yaml but is missing.")
        try:
            check_image(name, files[name], cap=_PROFILE_ASSET_MAX_BYTES, exact=False)
        except ConfigError as exc:
            raise _entry_fail(f"{version}/{exc}") from exc
    loose = sorted(n for n in files if n.startswith("assets/") and n not in named)
    if loose:
        raise _entry_fail(f"{version}/{loose[0]} is not named by profile.yaml.")
    return found
