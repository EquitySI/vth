"""A stored fit or version as a job again, from what it pinned (Spec 40 sections 5.3 and
8.3): the sources, the profile's content, the settings and the days."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from vector_trading.services.strategies.fit import Job
from vector_trading.services.strategies.request import normalise
from vector_trading.services.strategies.sources import Pinned

SETTINGS = ("correlation", "weights", "walk_forward", "holdout_months", "warn")


def job(
    data: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    settings: Mapping[str, Any],
    pins: Mapping[str, Any],
    *,
    end: str | None = None,
    **fields: Any,
) -> Job:
    """The job over the rows from ``data.start`` to ``end`` (``data.as_of`` by default).
    ``candidates`` carry ``alpha``, ``source_hash`` and ``params``; ``pins`` the whole
    ``backtest``, ``risk``, ``profile`` and the ``operators``."""
    request = {
        "dataset": data["dataset"],
        "profile": pins["profile"]["id"],
        "start": data["start"],
        "end": end or data["as_of"],
        "candidates": [
            {"alpha": c["alpha"], "params": c["params"]}
            for c in sorted(candidates, key=lambda c: c["alpha"])
        ],
        **{key: settings[key] for key in SETTINGS},
        "backtest": {
            key: value
            for key, value in pins["backtest"].items()
            if key not in ("start", "end") and value is not None
        },
        "risk": {key: value for key, value in pins["risk"].items() if value is not None},
    }
    held = Pinned(
        {c["alpha"]: c["source_hash"] for c in candidates},
        pins["profile"]["content"],
        pins["operators"],
    )
    return Job(normalise(request), pinned=held, **fields)
