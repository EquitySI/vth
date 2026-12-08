"""What a fit runs: its dataset's facts, its profile and each candidate's source, from the
files of today or from what a version pinned (Spec 40 sections 8.2 and 8.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.errors import VectorTradingError
from vector_trading.host import registry, resolve_params
from vector_trading.services import alpha_sources, profiles
from vector_trading.services import data as data_service
from vector_trading.services.backtest import operator_identity
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db
from vector_trading.services.strategies import members as member_runs
from vector_trading.services.strategies.errors import invalid
from vector_trading.services.strategies.members import Source


@dataclass(frozen=True)
class Pinned:
    """What a reproduce or a refit takes from a version instead of the files of today."""

    #: ``alpha -> source_hash``.
    sources: Mapping[str, str]
    profile: Mapping[str, Any]
    operators: Sequence[Sequence[str]]


def inputs(
    settings: Settings, request: Mapping[str, Any], pinned: Pinned | None
) -> tuple[dict[str, Any], Any, list[Source]]:
    """The dataset's facts, the profile and each candidate's source, with every problem of
    the request found before anything is computed."""
    problems: list[tuple[str, str]] = []
    info: dict[str, Any] = {}
    profile = None
    try:
        info = data_service.dataset_info(settings, request["dataset"])
    except VectorTradingError as exc:
        problems.append(("dataset", str(exc)))
    try:
        if pinned is None:
            profile = profiles.get_profile(settings, request["profile"])
        else:
            profile = _core.MarketProfile.from_dict(pinned.profile)
    except VectorTradingError as exc:
        problems.append(("profile", str(exc)))
    if pinned is None:
        sources = _file_sources(settings, request["candidates"], problems)
    else:
        sources = _pinned_sources(settings, request["candidates"], pinned, problems)
    if problems:
        raise invalid(problems)
    return info, profile, sources


def _file_sources(
    settings: Settings,
    candidates: Sequence[Mapping[str, Any]],
    problems: list[tuple[str, str]],
) -> list[Source]:
    """The candidates' sources as their files hold them now, each kept in the source store."""
    registry.discover_alphas(settings.alphas_dir)
    out = []
    for index, candidate in enumerate(candidates):
        name = candidate["alpha"]
        spec = registry.ALPHAS.get(name)
        if spec is None or spec._source is None or spec._unsafe or spec.file is None:
            problems.append((f"candidates[{index}].alpha", f"'{name}' is not an alpha."))
            continue
        try:
            resolve_params(spec, candidate["params"])
        except VectorTradingError as exc:
            problems.append((f"candidates[{index}].params", str(exc)))
            continue
        digest = registry.source_hash(spec._source)
        with db.connect(settings) as conn:
            if not alpha_sources.holds(conn, spec._source):
                first = (alpha_sources.registered(digest) or [name])[0]
                alpha_sources.record_file(conn, spec._source, first, Path(spec.file), db.now())
            first_saved = str((db.source(conn, digest) or {})["first_saved"])
        out.append(Source(name, dict(candidate["params"]), spec._source, digest, first_saved))
    return out


def _pinned_sources(
    settings: Settings,
    candidates: Sequence[Mapping[str, Any]],
    pinned: Pinned,
    problems: list[tuple[str, str]],
) -> list[Source]:
    out = []
    with db.connect(settings) as conn:
        for index, candidate in enumerate(candidates):
            name = candidate["alpha"]
            digest = pinned.sources[name]
            held = db.source(conn, digest)
            if held is None:
                problems.append(
                    (
                        f"candidates[{index}].alpha",
                        f"the source store has no source {digest} of '{name}'.",
                    )
                )
                continue
            out.append(
                Source(
                    name,
                    dict(candidate["params"]),
                    held["source"],
                    digest,
                    held["first_saved"],
                )
            )
    return out


def operators(settings: Settings, run_id: str, sources: Sequence[Source]) -> dict[str, Any]:
    """The custom operators of the fit, their sources kept, and why it cannot be saved."""
    found, problem = operator_identity(run_id)
    unsavable = None
    if problem is not None:
        found = []
        unsavable = f"its custom operators cannot be identified: {problem}."
    else:
        _, loaded = registry.operator_sources()
        with db.connect(settings) as conn:
            for name, digest in found:
                filename, text, _ = loaded[digest]
                first = (alpha_sources.registered(digest) or [Path(filename).stem])[0]
                first = name if first.startswith("<") else first
                alpha_sources.record(conn, text, first, "run", db.now())
    for source in sources:
        if member_runs.reaches_other_alphas(source.text):
            unsavable = (
                f"{source.alpha} runs other alphas by name, whose code a version cannot pin."
            )
    return {"operators": found, "unsavable": unsavable}
