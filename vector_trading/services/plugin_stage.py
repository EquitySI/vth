"""The stage check of ``vth plugins install``, as a public API (Spec 41 section 17.6).

A package is built into an empty folder, the stage (``pip install --no-deps --target <stage>
<folder>``). ``check_stage`` then applies the installer's checks to it: the stage rule (it
holds the one dist-info of the package and its one import package, nothing else; for a namespaced
id only ``vth/community_<owner_>/<slug_>/``, CCR-37-4 and CCR-37-14), the Python-only rule (a
``py3-none-any`` wheel with no compiled file, CCR-37-20) and the check child (a new
Python process loads every entry point of the kind from the stage). The community repository's
``make build`` calls it, so a build there is judged by the rules the installer applies; the
installer calls the same private functions of ``plugin_check``, so each rule exists once.

``check_stage`` builds nothing, reads no network and writes nothing outside a temporary folder of
the check child. The check child imports the staged code: run it only on code you trust, or in a
sandbox.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.contracts import GROUP_OF_KIND
from vector_trading.services.plugin_check import (
    _check,
    _folder_stage_problem,
    _namespaced_stage_problem,
)
from vector_trading.services.plugin_sources import _normalize, namespaced_id
from vector_trading.services.plugin_sources.compiled import stage_problem

__all__ = ["StageReport", "check_stage"]


@dataclass(frozen=True)
class StageReport:
    """The verdict on one stage: the package's ``name`` as checked, the staged ``version`` and
    import ``package`` (``None`` when the stage rule refused it), and ``error``, ``None`` when
    the stage would install."""

    name: str
    version: str | None
    package: str | None
    error: str | None

    @property
    def ok(self) -> bool:
        return self.error is None


def check_stage(name: str, stage: Path, *, kind: str) -> StageReport:
    """Judge the stage ``stage`` of the package ``name`` (its ``[project].name``: an id
    ``<owner>.<slug>``, or a legacy name) of the manifest ``kind`` (``[tool.vth].kind``:
    ``source``, ``execution`` or ``connector``) as ``vth plugins install`` does before it
    installs. ``ConfigError`` for a kind that is not one of the three."""
    groups: dict[str, str] = {str(key): value for key, value in GROUP_OF_KIND.items()}
    group = groups.get(kind)
    if group is None:
        raise ConfigError(f"kind must be one of {', '.join(sorted(groups))}; found {kind!r}.")
    parts = namespaced_id(name)
    if parts is not None:
        name = ".".join(parts)
        package: str | None = ids.import_path(*parts)
        problem, version = _namespaced_stage_problem(name, group, str(package), stage)
    else:
        name = _normalize(name)
        problem, version, package = _folder_stage_problem(name, group, stage)
        if package == "vth":
            problem = (
                f"the staged build of {name} holds vth/, the namespace of an <owner>.<slug> id; "
                "give the package's [project].name as written"
            )
            version = package = None
    problem = problem or stage_problem(stage)
    if problem is not None:
        return StageReport(name, None, None, problem)
    found = _check(name, stage, group)[name]
    if found["status"] != "ok":
        error = found["error"] or f"the staged {name} is {found['status']}"
        return StageReport(name, version, package, error)
    if found["version"] != version:
        error = f"the check loaded {name} {found['version']}, not the staged {version}"
        return StageReport(name, version, package, error)
    return StageReport(name, version, package, None)
