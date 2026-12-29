"""Which installed algorithm runs under which name (Spec 35 section 12); each package is alone.

A package is one installed distribution. It is linted and loaded by itself, and a failure is kept
as a problem of that package: it blocks the names the package claims and no other. A name that two
packages declare is refused for both, whatever the order. The checks of one package are those of
``plugins``.

A run of ``market`` or ``limit``, or of any other algorithm the core has, never comes here.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import cast

from vector_trading.services.execution.algos.base import ExecutionAlgo
from vector_trading.services.execution.errors import ExecutionPluginError

__all__ = [
    "AlgoProblem",
    "Discovery",
    "algo_package",
    "algo_problems",
    "discover_algos",
    "read_packages",
]


@dataclass(frozen=True)
class AlgoProblem:
    """Why ``package`` does not run under ``names``. A ``broken`` package failed its checks, so none
    of its algorithms runs; any other problem is about these names only."""

    package: str
    names: frozenset[str]
    error: ExecutionPluginError
    broken: bool


@dataclass(frozen=True)
class Discovery:
    """What one reading of the installed packages found."""

    #: The algorithms that may run, by name.
    algos: Mapping[str, ExecutionAlgo]
    problems: tuple[AlgoProblem, ...]
    #: The healthy algorithms of official packages under a name that the core has: the core's runs.
    beside: Mapping[str, ExecutionAlgo]

    def blocking(self, name: str) -> ExecutionPluginError | None:
        """Why a run of ``name``, which is not in ``algos``, is refused: the problem that has the
        name, else the first broken package, which may be the one that was meant. For a name that
        only one official package may have, that package alone can be the one that was meant."""
        from vector_trading.extensions.ids import pip_key
        from vector_trading.services.execution.algos import OFFICIAL_PACKAGES

        owner = OFFICIAL_PACKAGES.get(name)
        named = [item.error for item in self.problems if name in item.names]
        broken = [
            item.error
            for item in self.problems
            if item.broken and (owner is None or pip_key(item.package) == pip_key(owner))
        ]
        return next(iter(named + broken), None)


def _declared(algos: Iterable[object]) -> set[str]:
    """The names these algorithms declare; one whose name cannot be read declares none."""
    names = set()
    for algo in algos:
        with contextlib.suppress(Exception):
            name = getattr(algo, "name", None)
            if type(name) is str:
                names.add(name)
    return names


def _judge(package: str, entries: list[metadata.EntryPoint], claims: set[str]) -> dict[str, object]:
    """The algorithms of one package by name, every check passed, else ``EXEC_PLUGIN``. ``claims``
    gets every name the package claims, also when it fails on the way."""
    from vector_trading.services.execution import plugins

    claims.update(entry.name for entry in entries)
    found: dict[str, object] = {}
    linted: set[Path] = set()
    for entry in entries:
        algos = plugins._load_entry(entry, package)
        claims |= _declared(algos)
        for algo in algos:
            name = plugins._check_algo(algo, package)
            if name in found:
                raise plugins._error(
                    package,
                    name,
                    "collision",
                    f"execution algorithm package '{package}' declares '{name}' twice.",
                )
            sources = plugins._source_files(algo)
            if sources is None:
                raise plugins._error(
                    package,
                    name,
                    "lint",
                    f"execution algorithm package '{package}' algorithm '{name}' has no Python "
                    "source to check with lint_algo.",
                )
            fresh = [item for item in sources if item not in linted]
            plugins._lint_files(package, name, fresh)
            linted.update(fresh)
            found[name] = algo
    return found


def _tried(
    package: str, entries: list[metadata.EntryPoint]
) -> tuple[dict[str, object], AlgoProblem | None]:
    """One package alone: its algorithms, or its problem. Whatever its code raises stays here, but
    for a Ctrl-C of the user."""
    from vector_trading.services.execution import plugins

    claims: set[str] = set()
    try:
        return _judge(package, entries, claims), None
    except KeyboardInterrupt:
        raise
    except ExecutionPluginError as error:
        problem = error
    except BaseException as error:
        problem = plugins._raised(package, None, "load", error)
    problem.__cause__, problem.__suppress_context__ = None, True
    return {}, AlgoProblem(package, frozenset(claims), problem, broken=True)


def _entries() -> tuple[list[metadata.EntryPoint], list[AlgoProblem]]:
    """The installed entry points, and a problem for each distribution whose list of them cannot be
    read. ``importlib.metadata`` reads all lists at once and fails for all, so one that fails is
    looked for only then."""
    from vector_trading.extensions.ids import pip_key
    from vector_trading.services.execution import plugins

    with contextlib.suppress(Exception):
        return plugins._entry_points(), []
    entries: list[metadata.EntryPoint] = []
    problems: list[AlgoProblem] = []
    seen: set[str] = set()
    for dist in metadata.distributions():
        # The name of its folder, "<name>-<version>.dist-info": its METADATA may be damaged too.
        folder = Path(str(getattr(dist, "_path", "unknown"))).name
        package = plugins._clean(folder.partition("-")[0])
        if pip_key(package) in seen:
            continue  # the first one on the path is the one that Python imports
        seen.add(pip_key(package))
        try:
            entries.extend(dist.entry_points.select(group=plugins.ENTRY_POINT_GROUP))
        except Exception as error:
            problem = plugins._raised(package, None, "entry_points", error)
            problem.__cause__, problem.__suppress_context__ = None, True
            problems.append(AlgoProblem(package, frozenset(), problem, broken=True))
    return sorted(entries, key=lambda item: (item.name, item.value)), problems


def read_packages() -> Discovery:
    """Load every installed package, each on its own, and say which algorithm has which name."""
    from vector_trading.services.execution import plugins
    from vector_trading.services.execution.algos import BUILTIN_ALGOS, name_problem

    packages: dict[str, list[metadata.EntryPoint]] = {}
    entries, problems = _entries()
    for entry in entries:
        packages.setdefault(plugins._entry_package(entry), []).append(entry)
    offers: dict[str, dict[str, object]] = {}
    for package, declared_entries in packages.items():
        found, problem = _tried(package, declared_entries)
        if problem is not None:
            problems.append(problem)
        for name, algo in found.items():
            offers.setdefault(name, {})[package] = algo
    # A name that is not the package's to take is no claim: it would block the one that may have it.
    claimed = {
        name: item
        for item in reversed(problems)
        for name in item.names
        if name_problem(name, item.package) is None
    }
    algos: dict[str, ExecutionAlgo] = {}
    beside: dict[str, ExecutionAlgo] = {}
    owners: dict[str, str] = {}
    for name, offered in sorted(offers.items()):
        if name in BUILTIN_ALGOS:
            beside[name] = cast(ExecutionAlgo, next(iter(offered.values())))
            continue
        blocker, declared = claimed.get(name), sorted(offered)
        if blocker is None and len(declared) == 1:
            owners[name] = declared[0]
            algos[name] = cast(ExecutionAlgo, offered[declared[0]])
            continue
        if blocker is None:
            shown = " and package ".join(f"'{package}'" for package in declared)
            reason, text = (
                "collision",
                f"is declared by both package {shown}; uninstall one of them.",
            )
        else:
            reason = "claimed"
            text = (
                f"of package '{declared[0]}' is also claimed by the broken package "
                f"'{blocker.package}': {blocker.error}"
            )
        for package in declared:
            error = plugins._error(package, name, reason, f"execution algorithm '{name}' {text}")
            problems.append(AlgoProblem(package, frozenset({name}), error, broken=False))
    plugins._packages.clear()
    plugins._packages.update(owners)
    return Discovery(algos, tuple(problems), beside)


def discover_algos() -> dict[str, ExecutionAlgo]:
    """Every installed algorithm that may run, checked, sorted by name (Spec 35 section 12).

    It never raises for a package: ``algo_problems`` says what is left out and why. A built-in run
    never calls this.
    """
    return dict(read_packages().algos)


def algo_problems() -> tuple[AlgoProblem, ...]:
    """The installed packages, or single names of them, that do not run, each with its reason."""
    return read_packages().problems


def algo_package(name: str) -> str:
    """``"builtin"`` for a built-in, else the package that declared the discovered algorithm."""
    from vector_trading.services.execution import plugins
    from vector_trading.services.execution.algos import BUILTIN_ALGOS

    if name in BUILTIN_ALGOS:
        return plugins.BUILTIN_PACKAGE
    package = plugins._packages.get(name)
    if package is None:
        discover_algos()
        package = plugins._packages.get(name, "unknown")
    return package
