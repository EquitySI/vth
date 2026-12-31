"""What may be dispatched to a worker, and the job spec the main sends (DIST-04).

The allow-list names each compute command on its own (:data:`DISPATCHABLE`); anything else runs on
the main only. A command travels as an argv rebuilt from its parsed options, less the options that
name a file or text on the main, another home, a saved strategy of the main's store or the import
check turned off. A value that reads a file or standard input (``@FILE``, ``-``) never travels.
A download travels only from a source that needs no login (``sources.needs_login``: the core's own,
and an installed one whose manifest says ``credentials = []``); a broker market's dataset stays on
the main with its symbol list.
``alphas setup NAME --run`` (UX11-27) travels as one job with its whole matrix: the alpha name is
its one positional argument, and a setup that is only read (no ``--run``) never travels.

``bots command`` (FINAL-09) is a registered command of a bot, placed by its schedule and never by
an argv: its spec and its checks are in ``services/dispatch/command_spec``. A worker runs one only
when its owner started it with ``--accept-commands``.

The job spec holds the argv, the alpha source files the command loads, the datasets it reads (id
and fingerprint) and the versions of the plugins its alphas import or its download reads from. It
never holds a credential.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.dispatch.command_spec import COMMAND_KIND, check_command_spec

#: The commands a main may dispatch, each added by name after a check that it cannot touch an
#: account: a backtest, an optimization, a download from a source that needs no login, the
#: run of an alpha's setup (stored backtests only) and a bot's registered command that uses no
#: secret, on a worker whose owner accepts commands.
DISPATCHABLE: Mapping[str, str] = {
    "backtest": "vt.backtest.v1",
    "optimize": "vt.optimize.v1",
    "data download": "vt.data.download.v1",
    "alphas setup": "vt.alphas.setup.v1",
    COMMAND_KIND: "vt.bots.command.v1",
}
#: The positional arguments of a dispatchable command, by parameter name, in order.
ARGUMENTS: Mapping[str, tuple[str, ...]] = {"alphas setup": ("name",)}

#: Options that never travel, by command.
REFUSED_OPTIONS: Mapping[str, frozenset[str]] = {
    "backtest": frozenset(
        {
            "--source",
            "--book",
            "--book-json",
            "--validate",
            "--strategy",
            "--instruments",
            "--unsafe-imports",
        }
    ),
    "optimize": frozenset({"--source", "--experiment", "--instruments", "--unsafe-imports"}),
    "data download": frozenset(),
    "alphas setup": frozenset({"--source", "--unsafe-imports"}),
}
#: Never part of a dispatched argv: the output form, the home and the placement itself.
NEVER_OPTIONS = frozenset({"--json", "--ndjson", "--quiet", "--home", "--on"})
#: Options whose value is JSON or a file name: only inline JSON travels.
JSON_OPTIONS = frozenset({"--config", "--risk", "--sectors", "--legs"})

ALPHA_FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\.py$")
ALPHA_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MAX_FILE_BYTES = 1 << 20
MAX_FILES = 16


@dataclass(frozen=True)
class Option:
    name: str
    param: str
    flag: bool
    multiple: bool
    default: Any


def _click_command(path: str) -> Any:
    from vector_trading.services.remote.scopes_nodes import _click_command as find

    return find(path)


def _not_a_command(kind: str) -> None:
    if kind == COMMAND_KIND:
        raise ConfigError("a bot's command is placed by its schedule, not by arguments")


def options(kind: str) -> dict[str, Option]:
    """The options of a dispatchable command that may travel, by long name."""
    _not_a_command(kind)
    if kind not in DISPATCHABLE:
        raise ConfigError(f"'{kind}' cannot run on a worker; it runs on the main only")
    found: dict[str, Option] = {}
    refused = REFUSED_OPTIONS[kind] | NEVER_OPTIONS
    for param in _click_command(kind).params:
        if getattr(param, "param_type_name", "") != "option":
            continue
        names = [n for n in param.opts if n.startswith("--")]
        if not names or names[0] in refused:
            continue
        found[names[0]] = Option(
            names[0],
            str(param.name),
            bool(getattr(param, "is_flag", False)),
            bool(getattr(param, "multiple", False)),
            param.default,
        )
    return found


def _refused_value(kind: str, name: str, value: str) -> str | None:
    if value == "-" or value.startswith("@"):
        return f"{name} reads a file or standard input of the main; give the value inline"
    if name in JSON_OPTIONS and not value.lstrip().startswith(("{", "[")):
        return f"{name} names a file on the main; give it as inline JSON"
    return None


def build_argv(kind: str, given: Mapping[str, Any]) -> list[str]:
    """The argv of ``kind`` from the parsed parameters ``given``; refuses what cannot travel."""
    table = options(kind)
    refused = REFUSED_OPTIONS[kind]
    for param in _click_command(kind).params:
        value = given.get(str(param.name))
        names = [n for n in getattr(param, "opts", ()) if n.startswith("--")]
        if names and names[0] in refused and value not in (None, False, [], param.default):
            raise ConfigError(f"{names[0]} cannot be used with --on: it runs on the main only")
    argv = kind.split()
    for param in ARGUMENTS.get(kind, ()):
        argv.append(str(given.get(param) or ""))
    for option in table.values():
        value = given.get(option.param)
        if value is None or value == option.default or (option.multiple and not value):
            continue
        if option.flag:
            if value is True:
                argv.append(option.name)
            continue
        for item in value if option.multiple else [value]:
            text = str(item)
            problem = _refused_value(kind, option.name, text)
            if problem:
                raise ConfigError(problem)
            argv += [option.name, text]
    check_argv(kind, argv)
    return argv


def parse_argv(kind: str, argv: list[str]) -> dict[str, list[str] | bool]:
    """The options of a dispatched argv; refuses anything outside the allow-list."""
    _not_a_command(kind)
    if kind not in DISPATCHABLE:
        raise ConfigError(f"'{kind}' is not a dispatchable command")
    words = kind.split()
    if argv[: len(words)] != words or len(argv) > 256:
        raise ConfigError(f"the argv does not start with '{kind}'")
    table = options(kind)
    found: dict[str, list[str] | bool] = {}
    rest = argv[len(words) :]
    for param in ARGUMENTS.get(kind, ()):
        value = rest[0] if rest else ""
        if not ALPHA_NAME_RE.fullmatch(value):
            raise ConfigError(f"{kind} takes the alpha's name first, got {value!r}")
        found[param] = [value]
        rest = rest[1:]
    i = 0
    while i < len(rest):
        name = rest[i]
        option = table.get(name)
        if option is None:
            raise ConfigError(f"{name} is not an option a worker takes for {kind}")
        if name in found and not option.multiple:
            raise ConfigError(f"{name} is given twice")
        if option.flag:
            found[name] = True
            i += 1
            continue
        if i + 1 >= len(rest):
            raise ConfigError(f"{name} needs a value")
        value = rest[i + 1]
        problem = _refused_value(kind, name, value)
        if problem:
            raise ConfigError(problem)
        listed = found.setdefault(name, [])
        if isinstance(listed, list):
            listed.append(value)
        i += 2
    return found


def _one(found: Mapping[str, list[str] | bool], name: str) -> str | None:
    value = found.get(name)
    return value[0] if isinstance(value, list) and value else None


def _download_sources(found: Mapping[str, list[str] | bool]) -> list[str]:
    """The sources a download names, in ``--source`` and in its legs."""
    source, legs = _one(found, "--source"), _one(found, "--legs")
    named = [] if source is None else [source]
    if legs is None:
        return named
    try:
        parsed = json.loads(legs)
    except ValueError:
        raise ConfigError("--legs is not JSON") from None
    if not isinstance(parsed, list):
        raise ConfigError("--legs is a JSON list of legs")
    return named + [str(leg.get("source")) for leg in parsed if isinstance(leg, dict)]


def check_argv(kind: str, argv: list[str]) -> dict[str, list[str] | bool]:
    """``parse_argv`` plus the rules of a download: a source with no login, no market list."""
    found = parse_argv(kind, argv)
    if kind == "alphas setup" and found.get("--run") is not True:
        raise ConfigError("alphas setup runs on a worker only with --run; a setup read stays here")
    if kind != "data download":
        return found
    from vector_trading.services import markets, sources

    dataset_id = _one(found, "--id") or ""
    if markets.of_dataset(dataset_id):
        raise ConfigError(
            f"'{dataset_id}' is a broker market's dataset: its symbol list lives on the main, "
            "so it downloads on the main"
        )
    for name in _download_sources(found):
        if sources.needs_login(name):
            free = ", ".join(sorted(s for s in sources.SOURCES if not sources.needs_login(s)))
            raise ConfigError(
                f"source '{name}' is not installed here or may need a login; a download from it "
                f"runs on the main (a worker downloads from {free})"
            )
    return found


def recorded_sources(settings: Any, dataset_id: str) -> list[str]:
    """The sources a dataset of the main was downloaded from, as its sidecar says; none for a
    dataset that is not here or was not downloaded."""
    from vector_trading.services import data_fingerprint, dataset_meta

    path = data_fingerprint.dataset_file(settings, dataset_id)
    made = None if path is None else dataset_meta.recipe(dataset_meta.sidecar_path(path))
    legs = (made or {}).get("legs") or [made or {}]
    return sorted({str(leg["source"]) for leg in legs if leg.get("source")})


def download_needs_login(settings: Any, dataset_id: str) -> bool:
    """Whether the download that writes ``dataset_id`` may need a login and so stays on the main:
    the source of its broker market, else the sources it was downloaded from. A dataset whose source
    is not known counts as needing one, as a source that is not installed does."""
    from vector_trading.services import markets, sources

    market = markets.of_dataset(dataset_id)
    named = [markets.get(market[0]).broker] if market else recorded_sources(settings, dataset_id)
    return not named or any(sources.needs_login(name) for name in named)


# -- the job spec (at the main) -------------------------------------------------------------------


def _alpha_names(found: Mapping[str, list[str] | bool]) -> list[str]:
    names: list[str] = []
    alpha = _one(found, "--alpha") or _one(found, "name")
    combine = _one(found, "--combine")
    if combine is not None:
        for part in combine.split(","):
            name = part.split("=", 1)[0].strip()
            if name:
                names.append(name)
    elif alpha is not None:
        names.append(alpha)
    return names


def alpha_files(settings: Any, names: list[str]) -> dict[str, str]:
    """``{file name: source}`` of the alpha files of the main's alphas folder that register
    ``names``. Each file is loaded on its own (``load_source``), not through the registry of this
    process, which may hold an alpha of another folder."""
    from vector_trading.host import registry

    wanted = set(names)
    where: dict[str, Path] = {}
    for path in sorted(Path(settings.alphas_dir).glob("*.py")):
        if not wanted - set(where):
            break
        if path.name.startswith("_") or not ALPHA_FILE_RE.fullmatch(path.name):
            continue
        try:
            specs = registry.load_source(path.read_text(encoding="utf-8"), str(path))
        except Exception:  # noqa: S112 - a file that does not load registers nothing
            continue
        for spec in specs:
            where.setdefault(spec.name, path)
    files: dict[str, str] = {}
    for name in names:
        source = where.get(name)
        if source is None:
            raise ConfigError(f"alpha '{name}' is not in a file of the main's alphas folder")
        text = source.read_text(encoding="utf-8")
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            raise ConfigError(f"the file of alpha '{name}' is over 1 MiB")
        files[source.name] = text
    if len(files) > MAX_FILES:
        raise ConfigError(f"a job sends at most {MAX_FILES} alpha files")
    return files


def _imported_modules(source: str) -> set[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


def plugin_versions(sources: list[str]) -> list[dict[str, str]]:
    """The vth plugin distributions (with their versions) the alpha sources import."""
    from vector_trading.services.dispatch.readiness import installed_plugins

    plugins = {p["name"].lower(): p for p in installed_plugins()}
    owners = metadata.packages_distributions()
    needed: dict[str, dict[str, str]] = {}
    for source in sources:
        for module in sorted(_imported_modules(source)):
            for dist in owners.get(module, []):
                found = plugins.get(dist.lower())
                if found is not None:
                    needed[found["name"]] = {"name": found["name"], "version": found["version"]}
    return [needed[k] for k in sorted(needed)]


def _source_plugins(names: list[str]) -> list[dict[str, str]]:
    """The packages of the download sources that the core has no source of its own for: a worker
    without one of them cannot run the download."""
    from vector_trading.services import sources

    packages = {sources.package_of(name) for name in names if name not in sources.CORE_SOURCES}
    return [
        {"name": package, "version": metadata.version(package)}
        for package in sorted(p for p in packages if p is not None)
    ]


def job_spec(settings: Any, kind: str, argv: list[str]) -> dict[str, Any]:
    """The spec the main sends: argv, alpha files, datasets with fingerprints, plugins."""
    from vector_trading.services import data_fingerprint

    found = check_argv(kind, argv)
    files: dict[str, str] = {}
    wanted: list[str] = []
    needed: list[dict[str, str]] = []
    if kind in ("backtest", "optimize", "alphas setup"):
        dataset = _one(found, "--dataset")
        if dataset is None:
            raise ConfigError(
                "name a dataset with --dataset to run on a worker: an alpha's data recipe builds "
                "its panel from the main's OHLCV store"
            )
        wanted.append(dataset)
        names = _alpha_names(found)
        if not names:
            raise ConfigError("name the alpha with --alpha or --combine to run on a worker")
        files = alpha_files(settings, names)
    else:
        needed = _source_plugins(_download_sources(found))
        dataset_id = _one(found, "--id") or ""
        merge = _one(found, "--mode") == "merge"
        if merge and data_fingerprint.dataset_file(settings, dataset_id) is not None:
            wanted.append(dataset_id)
    datasets = []
    for dataset_id in wanted:
        path = data_fingerprint.dataset_file(settings, dataset_id)
        if path is None:
            raise ConfigError(f"dataset '{dataset_id}' is not on the main")
        datasets.append(data_fingerprint.describe(dataset_id, path))
    return {
        "kind": kind,
        "argv": argv,
        "files": files,
        "datasets": datasets,
        "plugins": plugin_versions(list(files.values())) + needed,
    }


def check_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """The worker's check of a spec it received; returns the clean spec or raises."""
    kind = str(spec.get("kind") or "")
    if kind == COMMAND_KIND:
        return check_command_spec(spec)
    argv = spec.get("argv")
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        raise ConfigError("argv is a list of strings")
    check_argv(kind, argv)
    files = spec.get("files") or {}
    if not isinstance(files, dict) or len(files) > MAX_FILES:
        raise ConfigError(f"files is a map of at most {MAX_FILES} alpha files")
    for name, text in files.items():
        if not ALPHA_FILE_RE.fullmatch(str(name)) or not isinstance(text, str):
            raise ConfigError(f"'{name}' is not an alpha file name")
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            raise ConfigError(f"alpha file '{name}' is over 1 MiB")
    datasets = spec.get("datasets") or []
    plugins = spec.get("plugins") or []
    if not isinstance(datasets, list) or not isinstance(plugins, list):
        raise ConfigError("datasets and plugins are lists")
    return {
        "kind": kind,
        "argv": list(argv),
        "files": dict(files),
        "datasets": [dict(d) for d in datasets if isinstance(d, dict)],
        "plugins": [dict(p) for p in plugins if isinstance(p, dict)],
    }


__all__ = [
    "ARGUMENTS",
    "COMMAND_KIND",
    "DISPATCHABLE",
    "REFUSED_OPTIONS",
    "build_argv",
    "check_argv",
    "check_spec",
    "download_needs_login",
    "job_spec",
    "options",
    "parse_argv",
    "plugin_versions",
    "recorded_sources",
]
