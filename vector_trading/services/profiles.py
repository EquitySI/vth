"""Market profiles: the built-in one and user YAML files (Spec 07 section 6).

A profile reference is a ``market_id`` or a path to a YAML file. Files in the user directory come
first: a user file with the ``market_id`` of a built-in overrides it. The profiles that left the
core (``MOVED_PROFILES``) come from their official plugins, which put a file into that directory.
``extends: <id>`` copies the fields of that profile, then applies the fields of the file. The merged
mapping is validated once, in Rust (``MarketProfile.from_dict``).

A profile has a kind (Spec 07 section 2.6). :func:`get_profile` refuses every kind but ``spot``
unless the caller names the kinds it takes, so a command that runs a profile never runs a
``stock`` or ``future`` one by accident.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from vector_trading import _core
from vector_trading.errors import ConfigError, ProfileValidationError, unknown_id
from vector_trading.lazy import yaml
from vector_trading.services.settings import Settings

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "profiles"
EXTENDS = "extends"
#: Every kind a profile can have; a caller that only reads or shows a profile takes them all.
KINDS = ("spot", "stock", "future")
PROFILE_SUFFIXES = (".yaml", ".yml")
#: The profiles that left the core: ``market_id`` -> the catalog id of the official plugin that has
#: it. A missing one names its plugin, and no other plugin may bring the id (``plugin_profiles``). A
#: file that a person has under such an id is read as any other.
MOVED_PROFILES: dict[str, str] = {
    "binance_perp": "equitysi/binance-perp",
    "vn_futures_vn30": "equitysi/vn-futures-vn30",
    "vn_stock_hose": "equitysi/vn-stock-hose",
    "vn_stock_hnx": "equitysi/vn-stock-hnx",
    "vn_stock_upcom": "equitysi/vn-stock-upcom",
}
#: The largest profile file that is read; a profile is a few hundred bytes.
MAX_PROFILE_BYTES = 1 << 20
_E = TypeVar("_E", bound=Exception)


@dataclass(frozen=True)
class ProfileFile:
    """Where one profile id comes from."""

    path: Path
    builtin: bool
    #: True when a user file replaces the built-in of the same ``market_id``.
    overrides: bool = False
    #: True for the file-name id of a user file whose ``market_id`` differs (not listed twice).
    alias: bool = False


def _problems(exc: Exception) -> list[str]:
    text = str(exc).splitlines()
    problems = [line.strip()[2:] for line in text if line.strip().startswith("- ")]
    return problems or [str(exc)]


def _mapping(text: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ProfileValidationError(f"profile is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileValidationError("profile must be a YAML mapping of field names to values.")
    return data


def _read(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_PROFILE_BYTES + 1)
    except OSError as exc:
        raise ConfigError(f"cannot read profile file {path}: {exc}") from exc
    if len(data) > MAX_PROFILE_BYTES:
        raise ConfigError(f"profile file {path} is larger than {MAX_PROFILE_BYTES} bytes.")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"profile file {path} is not UTF-8 text.") from exc


def _declared_id(path: Path) -> str:
    """The ``market_id`` a file declares, or its file name when it declares none."""
    try:
        data = _mapping(_read(path))
    except ConfigError:
        return path.stem
    market_id = data.get("market_id")
    return market_id if isinstance(market_id, str) and market_id else path.stem


def _inside(path: Path, directory: Path) -> bool:
    """True when ``path``, with every symlink and ``..`` resolved, is inside ``directory``."""
    return path.resolve().is_relative_to(directory.resolve())


def _yaml_files(directory: Path) -> list[Path]:
    """The profile files of ``directory``; a symlink that leads out of it is left out."""
    if not directory.is_dir():
        return []
    return sorted(
        p
        for p in directory.iterdir()
        if p.suffix in PROFILE_SUFFIXES and p.is_file() and _inside(p, directory)
    )


def profile_files(settings: Settings | None) -> dict[str, ProfileFile]:
    """Every profile id and its file: the user directory first, then the built-ins.

    A user file is found by its ``market_id``, and also by its file name when no other profile
    has that id; a file name never replaces a built-in.
    """
    files: dict[str, ProfileFile] = {}
    user_files = _yaml_files(settings.profiles_dir) if settings is not None else []
    for path in user_files:
        files.setdefault(_declared_id(path), ProfileFile(path, builtin=False))
    for path in _yaml_files(BUILTIN_DIR):
        profile_id = _declared_id(path)
        if profile_id in files:
            files[profile_id] = ProfileFile(files[profile_id].path, builtin=False, overrides=True)
        else:
            files[profile_id] = ProfileFile(path, builtin=True)
    for path in user_files:
        files.setdefault(path.stem, ProfileFile(path, builtin=False, alias=True))
    return dict(sorted(files.items()))


def _missing(error: _E, profile_id: str, needed_by: str | None = None) -> _E:
    """The refusal of a profile no file has; it names the plugin that serves the id, if one does,
    and with ``needed_by`` what extends it."""
    from vector_trading.services.plugin_starter import refused, serving

    out = refused(error, "profile", profile_id)
    if needed_by is not None and serving("profile", profile_id) is not None:
        out.args = (f"{out} ({needed_by} extends it)",)
    return out


def is_path(reference: str) -> bool:
    """True when ``reference`` names a file rather than a profile id."""
    return reference.endswith(PROFILE_SUFFIXES) or "/" in reference or "\\" in reference


def _merged(
    data: dict[str, Any],
    files: dict[str, ProfileFile],
    chain: tuple[str, ...],
    seen: frozenset[Path],
    path: Path | None = None,
) -> dict[str, Any]:
    """``data`` with its ``extends`` chain applied.

    ``chain`` holds the ids already visited (for the message) and ``seen`` their resolved files,
    so a cycle is found even when one file is reached by two ids. ``path`` is the file of ``data``.
    """
    if EXTENDS not in data:
        return data
    fields = dict(data)
    parent_id = fields.pop(EXTENDS)
    if not isinstance(parent_id, str) or not parent_id:
        raise ProfileValidationError("extends: must be the market_id of another profile.")
    market_id = fields.get("market_id")
    if not isinstance(market_id, str) or not market_id:
        raise ProfileValidationError(
            f"market_id: required in a profile that extends '{parent_id}'."
        )
    if market_id == parent_id:
        raise ProfileValidationError(
            f"market_id: must differ from the extended profile '{parent_id}'."
        )
    if parent_id not in files:
        raise _missing(
            ProfileValidationError(
                f"extends: profile '{parent_id}' was not found. "
                f"Available: {', '.join(files) or 'none'}."
            ),
            parent_id,
            f"the profile '{market_id}'" if path is None else path.name,
        )
    parent_path = files[parent_id].path.resolve()
    if parent_id in chain or parent_path in seen:
        cycle = " -> ".join([*chain, market_id, parent_id])
        raise ProfileValidationError(f"extends: cycle {cycle}.")
    parent = _mapping(_read(parent_path))
    if parent.get("market_id") == market_id:
        raise ProfileValidationError(
            f"market_id: must differ from the extended profile '{parent_id}'."
        )
    base = _merged(parent, files, (*chain, market_id), seen | {parent_path}, parent_path)
    return {**base, **fields}


def _applied(
    data: dict[str, Any], files: dict[str, ProfileFile], path: Path | None = None
) -> dict[str, Any]:
    """The mapping of the file ``path`` (or of YAML text) with its ``extends`` chain applied."""
    seen = frozenset() if path is None else frozenset({path.resolve()})
    return _merged(data, files, (), seen, path)


def _profile(data: dict[str, Any], files: dict[str, ProfileFile], path: Path | None = None) -> Any:
    return _core.MarketProfile.from_dict(_applied(data, files, path))


def parse_profile(text: str, settings: Settings | None = None) -> Any:
    """A ``MarketProfile`` from YAML text; raises ``ProfileValidationError`` with every problem.

    ``extends`` is looked up among the profiles of ``settings`` (the built-ins when ``None``).
    """
    return _profile(_mapping(text), profile_files(settings))


def list_profiles(settings: Settings) -> list[dict[str, Any]]:
    """Every profile with its validity; an invalid file is listed with its problems.

    ``kind``, ``profile_hash`` and ``settlement_days`` are those of the loaded profile. A file
    that does not load has the kind it names (``spot`` when it names none), an empty hash and no
    settlement days. ``tier``, ``owner`` and ``plugin`` say where the file comes from
    (``dataset_tier``): a file vth installed from the catalog carries its item's owner.
    """
    from vector_trading.services import dataset_tier

    files = profile_files(settings)
    out: list[dict[str, Any]] = []
    for profile_id, source in files.items():
        if source.alias:
            continue
        row: dict[str, Any] = {
            "id": profile_id,
            "builtin": source.builtin,
            "overrides": source.overrides,
            "file": source.path.name,
        }
        kind, profile_hash, settlement_days = "spot", "", None
        try:
            data = _applied(_mapping(_read(source.path)), files, source.path)
            if data.get("kind") in KINDS:
                kind = data["kind"]
            profile = _core.MarketProfile.from_dict(data)
            row["profile"] = profile.to_dict()
            row["valid"], row["problems"] = True, []
            profile_hash = profile.profile_hash
            settlement_days = row["profile"].get("settlement_days")
        except Exception as exc:
            row["profile"], row["valid"], row["problems"] = None, False, _problems(exc)
        row["kind"] = kind
        row["profile_hash"] = profile_hash
        row["settlement_days"] = settlement_days
        row.update(
            dataset_tier.item_fields(None)
            if source.builtin
            else dataset_tier.profile_fields(source.path)
        )
        out.append(row)
    return out


def _typed_locally(reference: str) -> bool:
    """True when ``reference`` is the ``--profile`` a person typed (``runner.local_profile``)."""
    from vector_trading.cli import runner

    return reference == runner.local_profile()


def profile_path(settings: Settings, reference: str, *, any_path: bool = False) -> Path:
    """The file ``reference`` names, resolved; the one place a profile path is accepted.

    By default the file must be inside the profiles directory, after symlinks and ``..`` are
    resolved, so a gateway, bot or server caller cannot read other files of this machine.
    ``any_path`` is only for a person on the local command line, and so is a ``--profile`` that
    person typed for ``backtest``, ``compare``, ``optimize`` or ``paper start``.
    """
    directory = settings.profiles_dir
    path = Path(reference).expanduser()
    if not (any_path or _typed_locally(reference)) and not _inside(path, directory):
        raise ConfigError(
            f"profile file '{reference}' is outside the profiles directory {directory}; "
            "put it there and give its id or its path."
        )
    if not path.is_file():
        raise unknown_id(ConfigError(f"profile file '{reference}' was not found."))
    return path.resolve()


def find_profile(settings: Settings, reference: str, *, any_path: bool = False) -> ProfileFile:
    """The file of ``reference``: a ``market_id`` or a YAML file path (see ``profile_path``)."""
    if is_path(reference):
        return ProfileFile(profile_path(settings, reference, any_path=any_path), builtin=False)
    files = profile_files(settings)
    if reference not in files:
        raise unknown_id(
            _missing(
                ConfigError(
                    f"profile '{reference}' was not found. Available: {', '.join(files) or 'none'}."
                ),
                reference,
            )
        )
    return files[reference]


def get_profile(
    settings: Settings,
    reference: str,
    *,
    any_path: bool = False,
    kinds: tuple[str, ...] = ("spot",),
    use: str = "this command",
) -> Any:
    """The ``MarketProfile`` named by ``reference``: a ``market_id`` or a YAML file path.

    A path must lead inside the profiles directory unless ``any_path`` (local command line only).
    A profile whose kind is not in ``kinds`` is refused; ``use`` names the caller in the message.
    """
    source = find_profile(settings, reference, any_path=any_path)
    profile = _profile(_mapping(_read(source.path)), profile_files(settings), source.path)
    if profile.kind not in kinds:
        raise ConfigError(
            f"Profile '{profile.market_id}' is kind {profile.kind}; "
            f"{use} takes kind {' or '.join(kinds)} profiles in this version."
        )
    return profile


def override_notice(profile_id: str) -> str:
    """The one-line notice for a user profile that replaces a built-in."""
    return f"Notice: the user profile '{profile_id}' overrides the built-in profile."


def init_text(market_id: str, extends: str | None, settings: Settings) -> str:
    """The YAML of a new profile file: ``extends`` one profile, or a copy of ``binance_spot``."""
    if extends is None:
        # Only copied, not run, so a user override of any kind can be the template.
        fields = get_profile(settings, "binance_spot", kinds=KINDS).to_dict()
        fields["market_id"] = market_id
        fields["description"] = f"Custom profile {market_id}"
        return yaml.safe_dump(fields, sort_keys=False)
    if is_path(extends):
        raise ConfigError("--extends takes a profile id, not a file path.")
    find_profile(settings, extends)
    if market_id == extends:
        raise ConfigError(
            f"the new profile's market_id must differ from '{extends}': choose another file name."
        )
    head = {EXTENDS: extends, "market_id": market_id, "description": f"{extends}, customised"}
    hint = "# Add only the fields that differ, for example:\n# taker_fee_bps: 7.5\n"
    return yaml.safe_dump(head, sort_keys=False) + hint


def init_profile(settings: Settings, output: Path, extends: str | None) -> dict[str, Any]:
    """Write a new profile file at ``output`` (never over an existing file) and validate it."""
    if output.suffix not in PROFILE_SUFFIXES:
        raise ConfigError(f"the profile file must end in .yaml or .yml: {output}")
    text = init_text(output.stem, extends, settings)
    parse_profile(text, settings)
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x") as handle:
            handle.write(text)
    except FileExistsError as exc:
        raise ConfigError(f"{output} already exists; choose another file.") from exc
    except OSError as exc:
        raise ConfigError(f"cannot write {output}: {exc}") from exc
    return {"file": str(output), "market_id": output.stem, "extends": extends}


def validate_yaml(text: str, settings: Settings | None = None) -> dict[str, Any]:
    """``{valid, problems, profile}`` for YAML text (the UI shows every problem at once); a valid
    profile also has its ``kind`` and ``profile_hash``."""
    try:
        profile = parse_profile(text, settings)
        return {
            "valid": True,
            "problems": [],
            "profile": profile.to_dict(),
            "kind": profile.kind,
            "profile_hash": profile.profile_hash,
        }
    except Exception as exc:
        return {"valid": False, "problems": _problems(exc), "profile": None}
